# -*- coding: utf-8 -*-
"""`.cathaydata` 数据包（7z 归档）的发现、校验与解压。

数据包格式与 0.5.26 版完全一致：一个标准 7z 归档，里面按安装目录的
相对路径存放程序文件。本模块只依赖 Python 标准库和内嵌的 7za.exe。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass

from . import constants as C

# Windows 下隐藏 7za 的控制台窗口
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ArchiveError(RuntimeError):
    """数据包读取 / 解压失败。"""


class InstallCancelled(RuntimeError):
    """用户取消了安装。"""


def resource_path(name: str) -> str:
    """取随程序分发的资源文件（兼容 PyInstaller 冻结环境）。"""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def sevenzip_exe() -> str:
    """定位 7za.exe：优先用随安装程序分发的副本。"""
    for cand in (resource_path(C.SEVENZIP_EXE), os.path.join(resource_path("assets"), C.SEVENZIP_EXE)):
        if os.path.isfile(cand):
            return cand
    for name in ("7za.exe", "7z.exe", "7z"):
        found = shutil.which(name)
        if found:
            return found
    raise ArchiveError(f"找不到解压组件 {C.SEVENZIP_EXE}，安装程序文件可能不完整。")


def _run(args, timeout=60):
    return subprocess.run(
        args,
        capture_output=True,
        timeout=timeout,
        creationflags=_CREATE_NO_WINDOW,
    )


@dataclass
class Entry:
    rel: str   # 归档内相对路径（反斜杠分隔）
    size: int
    is_dir: bool


@dataclass
class Package:
    """一个已识别的 CathayHub 数据包。"""
    path: str                 # 传给 7za 的归档路径（内嵌包是临时文件）
    embedded: bool            # 是否是内嵌在安装程序里的归档
    temp_file: str | None = None

    def cleanup(self):
        if self.temp_file:
            try:
                os.remove(self.temp_file)
            except OSError:
                pass
            self.temp_file = None


# ── 归档内容读取 ────────────────────────────────────────────

def _parse_slt(text: str) -> list[Entry]:
    entries: list[Entry] = []
    cur: dict | None = None
    started = False

    def flush():
        nonlocal cur
        if not cur:
            return
        p = cur.get("Path", "")
        if not p:
            cur = None
            return
        try:
            size = int(cur.get("Size", "0") or 0)
        except ValueError:
            size = 0
        attrs = cur.get("Attributes", "")
        is_dir = "D" in attrs.split() or cur.get("Folder") == "+"
        entries.append(Entry(p, size, is_dir))
        cur = None

    for line in text.splitlines():
        if line.startswith("----------"):
            started = True
            continue
        if not started:
            continue
        if line.startswith("Path = "):
            flush()
            cur = {"Path": line[7:]}
        elif " = " in line and cur is not None:
            k, v = line.split(" = ", 1)
            cur[k] = v
    flush()
    return entries


def list_entries(arc_path: str) -> list[Entry]:
    """列出归档内的全部条目（目录 + 文件）。"""
    r = _run([sevenzip_exe(), "l", "-slt", "-sccUTF-8", arc_path], timeout=120)
    if r.returncode != 0:
        msg = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        raise ArchiveError(f"数据包无法读取（可能已损坏）：{tail_lines(msg)}")
    return _parse_slt(r.stdout.decode("utf-8", "replace"))


def read_member_text(arc_path: str, member: str = "version.json") -> str | None:
    """从归档中直接读一个小文本文件；没有则返回 None。"""
    try:
        r = _run([sevenzip_exe(), "e", "-so", "-sccUTF-8", arc_path, member], timeout=60)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8-sig", "replace")


def tail_lines(text: str, n: int = 6) -> str:
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return " | ".join(lines[-n:]) if lines else "（无输出）"


# ── 白名单规则（沿用 0.5.26 安装程序的规则） ─────────────────

def _norm_rel(p: str) -> str:
    return p.replace("/", "\\")


def is_safe_rel(p: str) -> bool:
    """拒绝绝对路径与 .. 等越界路径。"""
    if not p or p.startswith(("\\", "/")):
        return False
    parts = _norm_rel(p).split("\\")
    if any(x in ("", ".", "..") for x in parts):
        return False
    if ":" in parts[0]:
        return False
    return True


def plan_install(entries: list[Entry]) -> tuple[list[str], list[str]]:
    """按白名单筛选要安装的文件。

    返回 (allowed, unknown)：
      allowed —— 允许安装的相对路径（保留归档里的原始大小写与反斜杠）
      unknown —— 不属于本软件、会被跳过并在日志里列出的条目

    规则只释放程序本体与随包文档，个人数据（设置、索引库、路径映射、
    搜索历史等）即使混进包里也不会安装。
    """
    allowed: list[str] = []
    unknown: list[str] = []
    for e in entries:
        if e.is_dir:
            continue
        raw = _norm_rel(e.rel)
        if not is_safe_rel(raw):
            unknown.append(e.rel)
            continue
        low = raw.lower()
        parts = low.split("\\")
        leaf = parts[-1]

        # 明确排除：个人数据、自检产物、安装程序自身
        if leaf.startswith("_selftest"):
            unknown.append(raw)
            continue
        if leaf in ("cathayviewer_settings.json", "cathayviewer_index.db",
                    "cathayhubsetup.exe", "7za.exe"):
            unknown.append(raw)
            continue
        # 搜索词历史 / 界面会话状态属于个人数据；新版首次运行会自动生成干净配置
        if leaf in ("cathaysearch.ini",):
            unknown.append(raw)
            continue

        if len(parts) == 1:
            if leaf.endswith(".exe") and "cathayhub" in leaf and "setup" not in leaf:
                allowed.append(raw)
                continue
            if leaf.endswith((".md", ".bat")) and "readme" not in leaf:
                allowed.append(raw)
                continue
            if leaf == "version.json":
                allowed.append(raw)
                continue
            unknown.append(raw)
            continue

        top = parts[0]
        if top.startswith("_internal"):
            allowed.append(raw)
            continue
        if top == "config":
            allowed.append(raw)
            continue
        if top == "runtime":
            if len(parts) > 1 and parts[1] == "filelocatorpro":
                allowed.append(raw)
                continue
            if leaf in ("hub_theme.qss", "indexes.json"):
                allowed.append(raw)
                continue
            unknown.append(raw)
            continue
        if top == "shared":
            if leaf in ("filelib.py", "path_translator.py"):
                allowed.append(raw)
                continue
            unknown.append(raw)
            continue
        unknown.append(raw)
    return allowed, unknown


# ── 内嵌归档 / 外部数据包的发现 ─────────────────────────────

def locate_embedded(exe_path: str) -> int | None:
    """检查 exe 末尾是否跟着内嵌归档：[exe][7z][size u64][MAGIC 16B]。"""
    try:
        size = os.path.getsize(exe_path)
        if size < C.EMBED_TRAILER + len(C.SEVENZIP_SIG):
            return None
        with open(exe_path, "rb") as f:
            f.seek(-C.EMBED_TRAILER, os.SEEK_END)
            trailer = f.read(C.EMBED_TRAILER)
            if trailer[8:] != C.EMBED_MAGIC:
                return None
            arc_size = struct.unpack("<Q", trailer[:8])[0]
            offset = size - C.EMBED_TRAILER - arc_size
            if arc_size <= 0 or offset < 0:
                return None
            f.seek(offset)
            if f.read(len(C.SEVENZIP_SIG)) != C.SEVENZIP_SIG:
                return None
            return offset
    except OSError:
        return None


def _open_embedded(exe_path: str, offset: int) -> Package:
    """把内嵌归档段拷到临时文件，供 7za 读取。"""
    size = os.path.getsize(exe_path)
    length = size - C.EMBED_TRAILER - offset
    fd, tmp = tempfile.mkstemp(prefix="cathayhub_embedded_", suffix=".7z")
    try:
        with os.fdopen(fd, "wb") as out, open(exe_path, "rb") as src:
            src.seek(offset)
            left = length
            while left > 0:
                chunk = src.read(min(1024 * 1024, left))
                if not chunk:
                    break
                out.write(chunk)
                left -= len(chunk)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return Package(tmp, embedded=True, temp_file=tmp)


def _validate_package(path: str) -> dict | None:
    """读 version.json 与条目表，判断是不是 CathayHub 数据包。"""
    try:
        entries = list_entries(path)
    except Exception:
        return None
    names = {_norm_rel(e.rel).lower() for e in entries if not e.is_dir}
    if C.LAUNCHER_EXE.lower() not in names:
        return None
    txt = read_member_text(path)
    info: dict = {"version": "", "app": "", "name": ""}
    if txt:
        try:
            j = json.loads(txt)
            info["version"] = str(j.get("version", "")).strip()
            info["app"] = str(j.get("app", "")).strip().lower()
            info["name"] = str(j.get("name", "")).strip()
        except Exception:
            pass
    # 有 CathayHub 主程序即视为候选；优先 app == hub 的版本
    info["is_hub"] = info["app"] == C.APP_ID or "cathayhub" in " ".join(names)
    return info


def find_package(exe_path: str, explicit: str | None = None) -> Package | None:
    """定位要安装的数据包。

    顺序：内嵌归档 → 显式路径 → 安装程序同目录下的 *.cathaydata。
    同目录多个数据包时：优先文件名带 CathayHub 的、版本号与安装程序一致的、
    最后按文件名排序取第一个合法包。
    """
    offset = locate_embedded(exe_path)
    if offset is not None:
        return _open_embedded(exe_path, offset)

    if explicit:
        p = os.path.abspath(explicit)
        if os.path.isfile(p):
            return Package(p, embedded=False)
        return None

    folder = os.path.dirname(os.path.abspath(exe_path))
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    cands = []
    for n in names:
        if not n.lower().endswith(C.DATA_EXT):
            continue
        full = os.path.join(folder, n)
        if not os.path.isfile(full):
            continue
        info = _validate_package(full)
        if not info or not info.get("is_hub"):
            continue
        score = 0
        if n == C.PACKAGE_NAME:
            score += 100
        if "cathayhub" in n.lower():
            score += 30
        if info.get("app") == C.APP_ID:
            score += 10
        if info.get("version") == C.VERSION:
            score += 20
        # 文件名里带的版本号也与安装程序一致
        if C.VERSION in n:
            score += 10
        cands.append((score, n, full))
    if not cands:
        return None
    cands.sort(key=lambda x: (-x[0], x[1]))
    return Package(cands[0][2], embedded=False)


def package_version(pkg: Package) -> str:
    txt = read_member_text(pkg.path)
    if not txt:
        return ""
    try:
        return str(json.loads(txt).get("version", "")).strip()
    except Exception:
        return ""


# ── 解压（带进度 / 日志 / 取消） ────────────────────────────

_PCT_RE = re.compile(r"(\d{1,3})%")


def extract_archive(arc_path: str, dest: str, total_bytes: int = 0,
                    progress_cb=None, log_cb=None, cancel_cb=None) -> int:
    """把 7z 归档解压到 dest（临时暂存目录）。

    返回解压的文件数。progress_cb(pct, item) 里 pct 为 0~100。
    """
    os.makedirs(dest, exist_ok=True)
    cmd = [sevenzip_exe(), "x", "-y", "-bb1", "-bsp1", "-sccUTF-8", "-o" + dest, arc_path]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=_CREATE_NO_WINDOW,
    )
    tail: list[str] = []
    buf = ""
    last_pct = -1
    seen_items: list[str] = []

    def handle_token(tok: str):
        nonlocal last_pct
        tok = tok.strip()
        if not tok:
            return
        m = _PCT_RE.search(tok)
        if m:
            pct = max(0, min(100, int(m.group(1))))
            if pct != last_pct:
                last_pct = pct
                if progress_cb:
                    progress_cb(pct, seen_items[-1] if seen_items else "")
        # 形如 "100% 12 - path" 或 "- path"
        if " - " in tok:
            item = tok.split(" - ", 1)[1].strip()
            if item:
                seen_items.append(item)
                if len(seen_items) > 5:
                    seen_items.pop(0)
        if tok.lower().startswith(("error", "warning", "can not", "cannot")):
            tail.append(tok)

    try:
        assert proc.stdout is not None
        fd = proc.stdout.fileno()
        while True:
            if cancel_cb and cancel_cb():
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
                raise InstallCancelled("CANCELLED")
            chunk = os.read(fd, 8192)
            if not chunk:
                break
            buf += chunk.decode("utf-8", "replace")
            # 7za 用 \r 刷新进度、\n 换行，两种都当分隔符
            parts = re.split(r"[\r\n]", buf)
            buf = parts.pop()
            for tok in parts:
                handle_token(tok)
        if buf:
            handle_token(buf)
        rc = proc.wait()
    finally:
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass
        if proc.stdout:
            try:
                proc.stdout.close()
            except Exception:
                pass

    if rc != 0:
        raise ArchiveError("解压数据包失败：" + tail_lines("\n".join(tail)))
    # 统计解压出的文件数
    n = 0
    for _root, _dirs, files in os.walk(dest):
        n += len(files)
    if n == 0:
        raise ArchiveError("数据包是空的，里面没有任何文件。")
    return n


def stats(entries: list[Entry], allowed: list[str]) -> tuple[int, int]:
    """已选安装文件的 (数量, 总字节数)。"""
    aset = {_norm_rel(x).lower() for x in allowed}
    n = 0
    total = 0
    for e in entries:
        if e.is_dir:
            continue
        if _norm_rel(e.rel).lower() in aset:
            n += 1
            total += e.size
    return n, total


def copy_with_progress(src: str, dst: str, length: int) -> None:
    """按块复制文件并保留时间戳（避免大文件一次读进内存）。"""
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        while True:
            chunk = fi.read(1024 * 1024)
            if not chunk:
                break
            fo.write(chunk)
    try:
        st = os.stat(src)
        os.utime(dst, (st.st_atime, st.st_mtime))
    except OSError:
        pass
