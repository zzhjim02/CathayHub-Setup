# -*- coding: utf-8 -*-
"""安装 / 升级 / 回滚 的核心逻辑（不依赖 Qt，可单独测试）。

无痛更新的要点：
  * 新版程序文件覆盖旧版，个人数据（索引库、设置、别名表、路径映射等）
    原样保留；安装目录里原有的额外文件也不会被删。
  * 先解压到临时暂存目录、校验完整后再落到安装目录；每个被覆盖的旧文件
    先备份，任何一步失败或用户取消都会恢复原状。
  * 已经装在别的路径时，自动把个人数据迁到新目录，再清理旧程序目录。
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import winreg
from dataclasses import dataclass, field

from . import archive as A
from . import constants as C

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class InstallError(RuntimeError):
    """给出可直接展示给用户的错误说明。"""


@dataclass
class InstallOptions:
    install_root: str = ""
    opt_desktop: bool = True
    opt_startmenu: bool = True
    opt_uninstall: bool = True
    opt_launch: bool = True
    reg_key: str = C.REG_KEY
    # 测试用：强制在某阶段失败，验证回滚
    fault_at: str = ""

    @property
    def target(self) -> str:
        return C.target_dir_for(self.install_root)


@dataclass
class InstallResult:
    ok: bool = False
    cancelled: bool = False
    error: str = ""
    target: str = ""
    version: str = C.VERSION
    file_count: int = 0
    total_bytes: int = 0
    preserved: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    relocated_from: str = ""
    seconds: float = 0.0


# ── 注册表与已安装版本检测 ───────────────────────────────────

def _split_hkcu(key: str) -> str:
    k = key.strip()
    if k.upper().startswith("HKCU"):
        k = k.split("\\", 1)[1] if "\\" in k else ""
        k = k.lstrip("\\:")
    return k


def ps_reg_path(reg_key: str) -> str:
    """HKCU\\Software\\... → HKCU:\\Software\\...（PowerShell 格式）。"""
    k = _split_hkcu(reg_key)
    return "HKCU:\\" + k if k else "HKCU:\\"


def read_reg(reg_key: str = C.REG_KEY) -> dict:
    """读卸载注册表里的全部字符串值。"""
    out: dict = {}
    try:
        sub = _split_hkcu(reg_key)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
            i = 0
            while True:
                try:
                    name, val, _typ = winreg.EnumValue(k, i)
                except OSError:
                    break
                out[name] = val
                i += 1
    except OSError:
        pass
    return out


def restore_reg(reg_key: str, snapshot: dict | None) -> None:
    """回滚：把注册表恢复到安装前快照。"""
    sub = _split_hkcu(reg_key)
    if not sub:
        return
    try:
        if snapshot is None:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass
            return
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub) as k:
            for name, val in snapshot.items():
                try:
                    winreg.SetValueEx(k, name, 0, winreg.REG_SZ, str(val))
                except OSError:
                    pass
    except OSError:
        pass


def _read_version_json(folder: str) -> str:
    for name in ("version.json", ".version", "version.txt"):
        p = os.path.join(folder, name)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8-sig", errors="ignore") as f:
                txt = f.read()
            if name.endswith(".json"):
                try:
                    return str(json.loads(txt).get("version", "")).strip()
                except Exception:
                    pass
            m = re.search(r"\d+\.\d+(?:\.\d+){0,2}", txt)
            if m:
                return m.group(0)
        except OSError:
            pass
    return ""


def _plausible_hub_dir(d: str) -> bool:
    if not d or not os.path.isdir(d):
        return False
    if os.path.isfile(os.path.join(d, C.LAUNCHER_EXE)):
        return True
    if os.path.isfile(os.path.join(d, "version.json")):
        return True
    return False


def candidate_install_dirs(reg_key: str = C.REG_KEY) -> list[str]:
    """候选安装目录。

    自定义 reg_key（测试 / 隔离环境）只看该注册表项登记的位置，不扫默认
    目录，避免把本机真实安装误判成"旧版本"而迁移或清理。
    """
    dirs: list[str] = []
    reg = read_reg(reg_key)
    if reg.get("InstallLocation"):
        dirs.append(reg["InstallLocation"])
    if reg_key == C.REG_KEY:
        for root in (
            C.default_install_root(),
            C.LEGACY_DEFAULT_ROOT,
            r"C:\Program Files",
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
        ):
            if root:
                d = C.target_dir_for(root)
                if d not in dirs:
                    dirs.append(d)
        for d in legacy_dirs():
            if d not in dirs:
                dirs.append(d)
    return dirs


def detect_installed_with_source(reg_key: str = C.REG_KEY) -> tuple[str, str, str]:
    """返回 (版本号, 安装目录, 来源)；来源为 'reg' / 'scan' / ''。"""
    reg = read_reg(reg_key)
    dirs = candidate_install_dirs(reg_key)
    found_loc = ""
    source = ""
    # 注册表登记的位置最权威
    if reg.get("InstallLocation") and _plausible_hub_dir(reg["InstallLocation"]):
        found_loc = reg["InstallLocation"]
        source = "reg"
    elif reg_key == C.REG_KEY:
        for d in dirs:
            if _plausible_hub_dir(d):
                found_loc = d
                source = "scan"
                break
    if not found_loc and reg_key == C.REG_KEY:
        # 老版本：目录名 / 注册表软件名带版本号（如 CathayHub 0.5.22）
        for _sub, loc in legacy_reg_entries(reg_key):
            if _plausible_hub_dir(loc):
                found_loc = loc
                source = "legacy"
                break
        if not found_loc:
            for d in legacy_dirs():
                if _plausible_hub_dir(d):
                    found_loc = d
                    source = "legacy"
                    break
    if not found_loc:
        return ("", "", "")
    ver = _read_version_json(found_loc)
    if not ver:
        ver = str(reg.get("DisplayVersion", "") or "").strip()
    return (ver, os.path.normpath(found_loc), source)


def detect_installed(reg_key: str = C.REG_KEY) -> tuple[str, str]:
    """检测本机已安装的 CathayHub，返回 (版本号, 安装目录)；没有则 ('','')。"""
    ver, loc, _src = detect_installed_with_source(reg_key)
    return (ver, loc)


# ── 老版本兼容：目录名 / 注册表软件名里带版本号 ─────────────
_LEGACY_NAME_RE = re.compile(r"^cathayhub.*\d+\.\d+", re.I)


def legacy_reg_entries(reg_key: str = C.REG_KEY) -> list[tuple[str, str]]:
    """枚举卸载注册表里带版本号的 CathayHub 旧项，返回 [(子键, InstallLocation)]。"""
    if reg_key != C.REG_KEY:
        return []
    sub = _split_hkcu(C.REG_KEY)
    base = sub.rsplit("\\", 1)[0]
    std = sub.lower()
    found: list[tuple[str, str]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as parent:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(parent, i)
                except OSError:
                    break
                i += 1
                full = base + "\\" + name
                if full.lower() == std:
                    continue
                try:
                    with winreg.OpenKey(parent, name) as k:
                        try:
                            disp = str(winreg.QueryValueEx(k, "DisplayName")[0] or "")
                        except OSError:
                            disp = ""
                        try:
                            loc = str(winreg.QueryValueEx(k, "InstallLocation")[0] or "")
                        except OSError:
                            loc = ""
                except OSError:
                    continue
                if "cathayhub" not in name.lower() and "cathayhub" not in disp.lower():
                    continue
                if _LEGACY_NAME_RE.match(name) or _LEGACY_NAME_RE.match(disp):
                    if _plausible_hub_dir(loc):
                        found.append((full, os.path.normpath(loc)))
    except OSError:
        pass
    return found


def legacy_dirs() -> list[str]:
    """扫描常见安装根目录下带版本号的 CathayHub 老目录。"""
    roots = [
        C.default_install_root(), C.LEGACY_DEFAULT_ROOT, r"C:\Program Files",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
    ]
    for _sub, loc in legacy_reg_entries():
        roots.append(os.path.dirname(loc))
    out: list[str] = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for n in names:
            if not _LEGACY_NAME_RE.match(n):
                continue
            d = os.path.normpath(os.path.join(root, n))
            if _plausible_hub_dir(d) and d not in out:
                out.append(d)
    return out


# ── 小工具 ──────────────────────────────────────────────────

def _psq(s: str) -> str:
    return str(s).replace("'", "''")


def _same_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(a))) == \
               os.path.normcase(os.path.normpath(os.path.abspath(b)))
    except Exception:
        return False


def _looks_like_hub_dir(d: str) -> bool:
    return os.path.isfile(os.path.join(d, C.LAUNCHER_EXE))


def _version_json_text() -> str:
    return json.dumps({"app": C.APP_ID, "name": "CathayHub", "version": C.VERSION},
                      ensure_ascii=False)


def _run_powershell(script: str, timeout: int = 90) -> tuple[int, str]:
    """用 -EncodedCommand 执行 PowerShell，中文与引号都不用转义。"""
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, creationflags=_CREATE_NO_WINDOW,
        )
    except FileNotFoundError:
        raise InstallError("找不到 PowerShell，无法创建快捷方式与卸载信息。")
    except subprocess.TimeoutExpired:
        raise InstallError("写入快捷方式 / 卸载信息超时。")
    out = r.stdout.decode("utf-8", "replace") if r.stdout else ""
    err = r.stderr.decode("utf-8", "replace") if r.stderr else ""
    # Windows PowerShell 5.1 的错误输出常为 UTF-16LE 或本地代码页，尽力解码
    if r.stderr and "\x00" in err:
        try:
            err = r.stderr.decode("utf-16-le", "replace")
        except Exception:
            pass
    msg = (err or out).strip()
    return r.returncode, msg


# ── 安装主流程 ──────────────────────────────────────────────

class Installer:
    def __init__(self, pkg: A.Package, opts: InstallOptions, *,
                 progress=None, log=None, cancel=None):
        self.pkg = pkg
        self.opts = opts
        self.progress = progress or (lambda pct, msg: None)
        self.log = log or (lambda msg: None)
        self.cancel = cancel or (lambda: False)
        self.result = InstallResult(target=opts.target)
        self._work: str | None = None
        self._staging = ""
        self._backup = ""
        self._backup_post = ""
        self._target_existed = False
        self._target_created = False
        self._created: list[str] = []
        self._overwritten: list[str] = []
        self._post_backups: list[tuple[str, str]] = []   # (rel_to_post_root, rel_to_backup)
        self._purged: list[str] = []                     # 卸载旧版时清掉的旧程序文件（回滚用）
        self._reg_purged = False
        self._legacy_reg_snapshots: list[tuple[str, dict]] = []
        self._uninstall_dir_existed = False
        self._old_location = ""
        self._old_version = ""
        self._old_source = ""
        self._post_touched = False
        self._reg_snapshot: dict | None = None
        self._fault = os.environ.get("CATHAY_SETUP_FAULT", "") or opts.fault_at

    # ---- 清理 ----
    def _cleanup_work(self):
        if self._work and os.path.isdir(self._work):
            shutil.rmtree(self._work, ignore_errors=True)
        self._work = None

    def _emit(self, pct: float, msg: str):
        try:
            self.progress(max(0.0, min(100.0, pct)), msg)
        except Exception:
            pass

    # ---- 入口 ----
    def run(self) -> InstallResult:
        t0 = time.time()
        res = self.result
        try:
            self._run_inner()
            if self._fault == "post":
                raise InstallError("测试注入：模拟写入快捷方式失败")
            res.ok = True
        except A.InstallCancelled as e:
            res.ok = False
            res.cancelled = True
            res.error = str(e)
            self.log("安装已取消，正在清理本次释放的文件…")
            self._rollback()
        except Exception as e:  # noqa: BLE001
            res.ok = False
            res.error = str(e) or e.__class__.__name__
            self.log("错误：" + res.error)
            self.log("安装失败，正在清理本次释放的文件，恢复安装前状态…")
            self._rollback()
        finally:
            res.seconds = time.time() - t0
            self._cleanup_work()
            self.pkg.cleanup()
        return res

    def _check_cancel(self):
        if self.cancel():
            raise A.InstallCancelled("CANCELLED")

    def _run_inner(self):
        opts = self.opts
        res = self.result
        target = opts.target
        res.target = target
        self._emit(0, "正在检查数据包…")
        self.log(f"CathayHub {C.VERSION} 安装程序")

        # 1) 读取数据包目录并按白名单筛选
        entries = A.list_entries(self.pkg.path)
        allowed, unknown = A.plan_install(entries)
        res.skipped = unknown
        allowed_low = {x.lower() for x in allowed}
        missing = [f for f in C.REQUIRED_FILES if f.lower() not in allowed_low]
        has_internal = any(low.startswith("_internal_viewer\\") for low in allowed_low)
        if missing or not has_internal:
            raise InstallError(
                "安装数据内容异常：里面找不到 CathayHub 工具主程序。\n"
                "为避免把不明文件装进电脑，安装已中止。\n"
                "请确认安装程序来自原始发布，或重新下载完整的安装包。"
            )
        pkg_ver = A.package_version(self.pkg)
        if pkg_ver and pkg_ver != C.VERSION:
            raise InstallError(
                f"数据包版本是 {pkg_ver}，与安装程序 {C.VERSION} 不匹配。\n"
                f"请使用配套的「{C.PACKAGE_NAME}」。"
            )
        n_files, total_bytes = A.stats(entries, allowed)
        res.file_count = n_files
        res.total_bytes = total_bytes
        if unknown:
            self.log("数据包内有以下条目不属于本软件，已跳过、不会安装：")
            for f in unknown[:20]:
                self.log("  - " + f)
            if len(unknown) > 20:
                self.log("  …另有 %d 项" % (len(unknown) - 20))

        # 2) 检测现有安装（升级 / 换目录迁移）
        old_ver, old_loc, old_src = detect_installed_with_source(opts.reg_key)
        self._old_version = old_ver
        self._old_source = old_src
        if _plausible_hub_dir(target):
            old_disp = old_ver or "旧版本"
            self.log(f"检测到已安装 {old_disp}，覆盖更新到 {C.VERSION}（保留现有额外文件与个人数据）")
        elif old_loc and old_src == "reg" and not _same_path(old_loc, target):
            self._old_location = old_loc
            self.log(f"检测到已安装 {old_ver or '旧版本'} 于 {old_loc}，将迁移到新位置 {target}")
        elif old_loc and old_src == "legacy" and not _same_path(old_loc, target):
            self._old_location = old_loc
            self.log(f"检测到老版本 {old_ver or '旧版'} 于 {old_loc}（旧目录名/注册表名带版本号），"
                     f"将迁移个人数据并规范化为 {target}")
        elif old_loc and old_src == "scan" and not _same_path(old_loc, target):
            # 只在默认路径扫到的可移植安装：不迁移、不删除， respected 原目录
            self.log(f"检测到另有可移植安装于 {old_loc}（未在注册表登记），本次将装到 {target}，原目录保持不动")

        # 3) 解压到临时暂存目录
        self._work = tempfile.mkdtemp(prefix="cathayhub_setup_")
        self._staging = os.path.join(self._work, "staging")
        self._backup = os.path.join(self._work, "backup")
        self._backup_post = os.path.join(self._work, "backup_post")
        os.makedirs(self._staging, exist_ok=True)
        self.log(f"开始解压安装数据：共 {n_files} 个文件、约 {total_bytes / 1048576:.0f} MB。"
                 "解压期间可以离开，本页会持续显示进度。")

        def on_extract(pct, item):
            self._emit(2 + pct * 0.70, f"正在解压安装数据… {pct}%")

        def on_cancel():
            return bool(self.cancel())

        A.extract_archive(self.pkg.path, self._staging, total_bytes,
                          progress_cb=on_extract, log_cb=self.log, cancel_cb=on_cancel)
        self._check_cancel()
        # 暂存目录里应有必需的主程序
        for req in C.REQUIRED_FILES:
            if not os.path.isfile(os.path.join(self._staging, req)):
                raise InstallError(f"数据包解压后缺少必要文件：{req}，安装已中止。")

        # 4) 先卸载旧版（清旧程序文件与注册表卸载项，保留个人数据），再装新版
        self._purge_old(allowed)
        self._apply(allowed)

        # 5) 写卸载程序、快捷方式、注册表、版本标记
        if self._fault == "apply":
            raise InstallError("测试注入：模拟落盘后失败")
        self._emit(94, "正在创建快捷方式与卸载程序…")
        self._finalize()
        if self._fault == "post":
            raise InstallError("测试注入：模拟写入快捷方式失败")
        self._emit(100, "安装完成")
        self.log("安装完成。")

    # ---- 卸载旧版：清掉旧版程序文件与注册表卸载项，个人数据留着 ----
    def _purge_old(self, allowed: list[str]):
        target = self.result.target
        if not _plausible_hub_dir(target):
            return
        new_low = {x.lower() for x in allowed}
        keep_low = set(C.USER_KEEP)
        prog_ext = {'.exe', '.dll', '.pyd', '.pyc', '.bat', '.ps1', '.ini', '.pdb', '.ico'}
        prog_dirs = ('_internal_', 'runtime\\', 'config\\', 'shared\\')
        removed = 0
        for root, _dirs, files in os.walk(target, topdown=False):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, target).replace("/", "\\")
                low = rel.lower()
                if low in keep_low or low in new_low:
                    continue
                base = os.path.basename(low)
                is_prog = (
                    low.startswith(prog_dirs)
                    or os.path.splitext(base)[1] in prog_ext
                    or base == 'version.json'
                    or (base.startswith(('使用', 'cathayhub')) and base.endswith(('.md', '.txt')))
                )
                if not is_prog:
                    continue
                bp = os.path.join(self._backup, "purged", rel)
                try:
                    os.makedirs(os.path.dirname(bp), exist_ok=True)
                    shutil.copy2(full, bp)
                    os.remove(full)
                    self._purged.append(rel)
                    removed += 1
                except OSError:
                    pass
            if os.path.normcase(os.path.abspath(root)) != os.path.normcase(os.path.abspath(target)):
                try:
                    if not os.listdir(root):
                        os.rmdir(root)
                except OSError:
                    pass
        # 清掉注册表卸载项（安装结束会重写为 0.5.32；失败回滚会恢复快照）
        if self._reg_snapshot is None:
            self._reg_snapshot = read_reg(self.opts.reg_key) or None
        rk = ps_reg_path(self.opts.reg_key)
        _run_powershell(
            "$ErrorActionPreference = 'SilentlyContinue'; "
            f"$rk = '{_psq(rk)}'; "
            "if (Test-Path $rk) { Remove-Item -Path $rk -Recurse -Force }"
        )
        self._reg_purged = True
        # 清掉旧卸载脚本（_finalize 会写新脚本）
        undir = os.path.join(self.opts.install_root, C.UNINSTALL_DIR_NAME)
        for name in (C.UNINSTALL_BAT_NAME, C.UNINSTALL_PS1_NAME):
            p = os.path.join(undir, name)
            if os.path.isfile(p):
                bp = os.path.join(self._backup_post, "_post_" + name)
                try:
                    os.makedirs(self._backup_post, exist_ok=True)
                    shutil.copy2(p, bp)
                    self._post_backups.append((p, bp))
                    os.remove(p)
                except OSError:
                    pass
        self.log(f"已卸载旧版：清理 {removed} 个旧程序文件与注册表卸载项，个人数据已保留。")

    # ---- 落盘 ----
    def _apply(self, allowed: list[str]):
        target = self.result.target
        opts = self.opts
        self._target_existed = os.path.isdir(target)
        os.makedirs(target, exist_ok=True)
        self._target_created = not self._target_existed

        keep_low = set(C.USER_KEEP)
        new_low = {x.lower() for x in allowed}
        prog_ext = {'.exe', '.dll', '.pyd', '.pyc', '.bat', '.ps1', '.ini', '.pdb', '.ico'}
        prog_dirs = ('_internal_', 'runtime\\', 'config\\', 'shared\\')
        # 换目录安装：先把旧位置的个人数据与用户额外文件迁过来，再释放新版
        old = self._old_location
        if old and os.path.isdir(old) and not _same_path(old, target):
            moved = 0
            for root, _dirs, files in os.walk(old):
                for fn in files:
                    s = os.path.join(root, fn)
                    rel = os.path.relpath(s, old).replace("/", "\\")
                    low = rel.lower()
                    base = os.path.basename(low)
                    if low not in keep_low:
                        if low in new_low or low.startswith(prog_dirs):
                            continue
                        if os.path.splitext(base)[1] in prog_ext or base == 'version.json':
                            continue
                    d = os.path.join(target, rel)
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    if os.path.exists(d):
                        bpath = os.path.join(self._backup, rel)
                        os.makedirs(os.path.dirname(bpath), exist_ok=True)
                        shutil.copy2(d, bpath)
                        self._overwritten.append(rel)
                    else:
                        self._created.append(rel)
                    shutil.copy2(s, d)
                    moved += 1
            if moved:
                self.log(f"已从旧安装位置迁移 {moved} 个个人数据与用户文件。")
                self.result.relocated_from = old
        # 按路径深度/字母排序，保证进度稳定
        ordered = sorted(allowed, key=lambda s: s.lower())
        total = len(ordered)
        preserved: list[str] = []
        last_pct = -1
        for i, rel in enumerate(ordered):
            self._check_cancel()
            rel_win = rel.replace("/", "\\")
            low = rel_win.lower()
            src = os.path.join(self._staging, rel_win)
            dst = os.path.join(target, rel_win)
            if not os.path.isfile(src):
                continue
            if low in keep_low and os.path.exists(dst):
                preserved.append(rel_win)
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                bpath = os.path.join(self._backup, rel_win)
                os.makedirs(os.path.dirname(bpath), exist_ok=True)
                shutil.copy2(dst, bpath)
                self._overwritten.append(rel_win)
            else:
                self._created.append(rel_win)
            tmp = dst + ".~cathaytmp"
            try:
                shutil.copy2(src, tmp)
                os.replace(tmp, dst)
            except PermissionError:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                raise InstallError(
                    f"无法写入 {rel_win}：文件可能正被其他程序占用。\n"
                    "请先关闭正在运行的 CathayHub（阅读器 / 搜索 / 索引 / 统一入口）后重试。"
                )
            except OSError as e:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                raise InstallError(f"写入 {rel_win} 失败：{e}")
            pct = 72 + (i + 1) * 20.0 / max(1, total)
            if int(pct) != last_pct and (i % 5 == 0 or i == total - 1):
                last_pct = int(pct)
                self._emit(pct, f"正在安装文件…（{i + 1}/{total}）")
            if i == 0 or i == total - 1:
                self.log(f"已释放 {i + 1}/{total}：{rel_win}")
        if preserved:
            self.result.preserved = preserved
            self.log(f"已保留 {len(preserved)} 项原有个人数据 / 配置。")

    # ---- 收尾：卸载程序 + 快捷方式 + 注册表 ----
    def _finalize(self):
        opts = self.opts
        target = self.result.target
        launcher = os.path.join(target, C.LAUNCHER_EXE)
        if not os.path.isfile(launcher):
            raise InstallError(f"主程序缺失：{launcher}")
        root = opts.install_root
        undir = os.path.join(root, C.UNINSTALL_DIR_NAME)
        os.makedirs(undir, exist_ok=True)
        bat = os.path.join(undir, C.UNINSTALL_BAT_NAME)
        ps1 = os.path.join(undir, C.UNINSTALL_PS1_NAME)

        # 备份旧卸载脚本（万一回滚）
        for p in (bat, ps1):
            if os.path.isfile(p):
                tag = "_post_" + os.path.basename(p)
                bp = os.path.join(self._backup_post, tag)
                os.makedirs(self._backup_post, exist_ok=True)
                shutil.copy2(p, bp)
                self._post_backups.append((p, bp))

        self._write_uninstall_scripts(undir, target)
        script = self._build_post_script(undir, bat)
        self._post_touched = True
        if self._reg_snapshot is None:
            self._reg_snapshot = read_reg(opts.reg_key) or None
        rc, msg = _run_powershell(script)
        if rc != 0:
            raise InstallError(f"快捷方式 / 注册表写入失败（PowerShell {rc}）：{msg[:300]}")

        # 版本标记（与数据包一致、规范 JSON）
        vj = os.path.join(target, "version.json")
        low = "version.json"
        if low not in {x.lower() for x in self._created} and low not in {x.lower() for x in self._overwritten}:
            if os.path.exists(vj):
                bpath = os.path.join(self._backup, "version.json")
                os.makedirs(os.path.dirname(bpath), exist_ok=True)
                shutil.copy2(vj, bpath)
                self._overwritten.append("version.json")
            else:
                self._created.append("version.json")
        with open(vj, "w", encoding="ascii", newline="\n") as f:
            f.write(_version_json_text())

        # 老版本带版本号的注册表软件名：统一规范成现在的 CathayHub
        for sub, _loc in legacy_reg_entries(opts.reg_key):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
                    snap = {}
                    i = 0
                    while True:
                        try:
                            n, v, _t = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        snap[n] = v
                        i += 1
                self._legacy_reg_snapshots.append((sub, snap))
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass
        # 换目录成功：清理旧程序目录及旧卸载目录
        old = self._old_location
        if old and os.path.isdir(old) and not _same_path(old, target) and _looks_like_hub_dir(old):
            old_root = os.path.dirname(old)
            if os.path.basename(old).lower() == C.INSTALL_DIR_NAME.lower():
                shutil.rmtree(old, ignore_errors=True)
                old_un = os.path.join(old_root, C.UNINSTALL_DIR_NAME)
                if os.path.isdir(old_un) and os.path.isfile(os.path.join(old_un, C.UNINSTALL_PS1_NAME)):
                    shutil.rmtree(old_un, ignore_errors=True)
                self.log(f"已清理旧安装目录：{old}")

    def _write_uninstall_scripts(self, undir: str, target: str):
        desktop_lnk = C.DESKTOP_LNK
        sf = r"$env:APPDATA\Microsoft\Windows\Start Menu\Programs\%s" % C.START_MENU_GROUP
        lines = [
            "$ErrorActionPreference = 'SilentlyContinue'",
            f"$dst = '{_psq(target)}'",
            'if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }',
            "$desk = [Environment]::GetFolderPath('Desktop')",
            f'$lnk = Join-Path $desk \'{_psq(desktop_lnk)}\'',
            'if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk -Force }',
            f"$sf = \"{sf}\"",
        ]
        for _exe, lnk in C.TOOL_EXES:
            lines.append(f"$l = Join-Path $sf '{_psq(lnk)}'")
            lines.append('if (Test-Path -LiteralPath $l) { Remove-Item -LiteralPath $l -Force }')
        lines += [
            f"$rk = '{_psq(ps_reg_path(self.opts.reg_key))}'",
            'if (Test-Path $rk) { Remove-Item -Path $rk -Recurse -Force }',
            "Write-Host 'CathayHub 已卸载。'",
        ]
        ps1 = os.path.join(undir, C.UNINSTALL_PS1_NAME)
        with open(ps1, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")
        bat = os.path.join(undir, C.UNINSTALL_BAT_NAME)
        with open(bat, "w", encoding="gbk", newline="\r\n") as f:
            f.write("@echo off\n")
            f.write(f'powershell -NoProfile -ExecutionPolicy Bypass -File "{ps1}"\n')
            f.write("pause\n")

    def _build_post_script(self, undir: str, bat: str) -> str:
        opts = self.opts
        target = self.result.target
        launcher = os.path.join(target, C.LAUNCHER_EXE)
        ps: list[str] = [
            "$ErrorActionPreference = 'Stop'",
            "$ws = New-Object -ComObject WScript.Shell",
        ]
        if opts.opt_desktop:
            ps += [
                "$desk = [Environment]::GetFolderPath('Desktop')",
                f"$p = Join-Path $desk '{_psq(C.DESKTOP_LNK)}'",
                "$s = $ws.CreateShortcut($p)",
                f"$s.TargetPath = '{_psq(launcher)}'",
                f"$s.WorkingDirectory = '{_psq(target)}'",
                "$s.Description = 'CathayHub 学术书库工具'",
                "$s.Save()",
            ]
        if opts.opt_startmenu:
            ps += [
                f"$folder = Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs\\{_psq(C.START_MENU_GROUP)}'",
                "New-Item -ItemType Directory -Path $folder -Force | Out-Null",
            ]
            for exe_name, lnk_name in C.TOOL_EXES:
                tgt = os.path.join(target, exe_name)
                if not os.path.isfile(tgt):
                    continue
                ps += [
                    f"$s = $ws.CreateShortcut((Join-Path $folder '{_psq(lnk_name)}'))",
                    f"$s.TargetPath = '{_psq(tgt)}'",
                    f"$s.WorkingDirectory = '{_psq(target)}'",
                    "$s.Save()",
                ]
        rk = ps_reg_path(opts.reg_key)
        today = time.strftime("%Y%m%d")
        uninstall = f'cmd /c "{bat}"'
        ps += [
            f"$rk = '{_psq(rk)}'",
            "New-Item -Path $rk -Force | Out-Null",
            f"Set-ItemProperty -Path $rk -Name 'DisplayName' -Value '{_psq(C.DISPLAY_NAME)}'",
            f"Set-ItemProperty -Path $rk -Name 'DisplayVersion' -Value '{C.VERSION}'",
            f"Set-ItemProperty -Path $rk -Name 'Version' -Value '{C.VERSION}'",
            f"Set-ItemProperty -Path $rk -Name 'InstallDate' -Value '{today}'",
            f"Set-ItemProperty -Path $rk -Name 'Publisher' -Value '{C.PUBLISHER}'",
            f"Set-ItemProperty -Path $rk -Name 'DisplayIcon' -Value '{_psq(launcher)}'",
            f"Set-ItemProperty -Path $rk -Name 'UninstallString' -Value '{_psq(uninstall)}'",
            f"Set-ItemProperty -Path $rk -Name 'InstallLocation' -Value '{_psq(target)}'",
        ]
        return "\n".join(ps)

    # ---- 回滚 ----
    def _rollback(self):
        target = self.result.target
        try:
            # 0) 还原卸载旧版时清掉的旧程序文件
            for rel in self._purged:
                bp = os.path.join(self._backup, "purged", rel.replace("\\", os.sep))
                dp = os.path.join(target, rel.replace("\\", os.sep))
                if os.path.isfile(bp):
                    try:
                        os.makedirs(os.path.dirname(dp), exist_ok=True)
                        shutil.copy2(bp, dp)
                    except OSError:
                        pass
            # 1) 删除本次新建的文件
            for rel in self._created:
                p = os.path.join(target, rel.replace("\\", os.sep))
                try:
                    if os.path.isfile(p):
                        os.remove(p)
                except OSError:
                    pass
            # 2) 还原被覆盖的文件
            for rel in self._overwritten:
                bp = os.path.join(self._backup, rel.replace("\\", os.sep))
                dp = os.path.join(target, rel.replace("\\", os.sep))
                if os.path.isfile(bp):
                    try:
                        os.makedirs(os.path.dirname(dp), exist_ok=True)
                        shutil.copy2(bp, dp)
                    except OSError:
                        pass
            # 3) 还原旧卸载脚本
            for p, bp in self._post_backups:
                try:
                    if os.path.isfile(bp):
                        shutil.copy2(bp, p)
                except OSError:
                    pass
            # 4) 清理空目录（不动原有的额外文件）
            if os.path.isdir(target):
                if self._target_created:
                    shutil.rmtree(target, ignore_errors=True)
                else:
                    for root, dirs, files in os.walk(target, topdown=False):
                        try:
                            if not os.listdir(root):
                                os.rmdir(root)
                        except OSError:
                            pass
            # 5) 恢复注册表快照 / 清理全新安装刚写的快捷方式
            if self._post_touched or self._reg_purged:
                restore_reg(self.opts.reg_key, self._reg_snapshot)
                for sub, snap in self._legacy_reg_snapshots:
                    try:
                        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub) as k:
                            for n, v in snap.items():
                                try:
                                    winreg.SetValueEx(k, n, 0, winreg.REG_SZ, str(v))
                                except OSError:
                                    pass
                    except OSError:
                        pass
                if self._target_created:
                    try:
                        self._cleanup_post_after_failure()
                    except Exception:
                        pass
            self.log("清理完成，已恢复到安装前的状态。")
        except Exception as e:  # noqa: BLE001
            self.log("清理时出现问题：" + str(e))

    def _cleanup_post_after_failure(self):
        rk = ps_reg_path(self.opts.reg_key)
        lines = [
            "$ErrorActionPreference = 'SilentlyContinue'",
            "$ws = New-Object -ComObject WScript.Shell",
            "$desk = [Environment]::GetFolderPath('Desktop')",
            f"$p = Join-Path $desk '{_psq(C.DESKTOP_LNK)}'",
            "if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }",
            f"$sf = Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs\\{_psq(C.START_MENU_GROUP)}'",
        ]
        for _exe, lnk in C.TOOL_EXES:
            lines.append(f"$p = Join-Path $sf '{_psq(lnk)}'")
            lines.append("if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }")
        lines += [
            f"$rk = '{_psq(rk)}'",
            "if (Test-Path $rk) { Remove-Item -Path $rk -Recurse -Force }",
        ]
        _run_powershell("\n".join(lines), timeout=45)
        # 卸载目录若只剩本次生成的脚本，一并清理
        undir = os.path.join(self.opts.install_root, C.UNINSTALL_DIR_NAME)
        try:
            if os.path.isdir(undir):
                shutil.rmtree(undir, ignore_errors=True)
        except OSError:
            pass


def install(pkg: A.Package, opts: InstallOptions, *, progress=None, log=None, cancel=None) -> InstallResult:
    return Installer(pkg, opts, progress=progress, log=log, cancel=cancel).run()


def auto_plan_defaults(exe_path: str, plan: dict) -> tuple[A.Package | None, InstallOptions]:
    """解析 --auto 的 plan.json。"""
    pkg_path = plan.get("hub_package") or plan.get("package")
    pkg = A.find_package(exe_path, pkg_path)
    reg = str(plan.get("reg_key") or C.REG_KEY)
    opts = InstallOptions(
        install_root=str(plan.get("install_root") or plan.get("install_dir") or C.default_install_root()),
        opt_desktop=bool(plan.get("opt_desktop", False)),
        opt_startmenu=bool(plan.get("opt_startmenu", False)),
        opt_uninstall=bool(plan.get("opt_uninstall", True)),
        opt_launch=bool(plan.get("opt_launch", False)),
        reg_key=reg,
        fault_at=str(plan.get("fault_at") or ""),
    )
    # 兼容旧 plan 字段：install_dir 若本身以 \CathayHub 结尾，取其父目录
    root = os.path.normpath(opts.install_root)
    if os.path.basename(root).lower() == C.INSTALL_DIR_NAME.lower():
        root = os.path.dirname(root)
    opts.install_root = os.path.normpath(root)
    return pkg, opts
