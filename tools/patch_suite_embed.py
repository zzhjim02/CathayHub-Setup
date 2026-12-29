# -*- coding: utf-8 -*-
"""修补「Cathay 全家桶安装程序.exe」内嵌 embed 模块：

问题：原 embed.plan_install 的白名单在多个分支里跳过顶层 version.json，
      导致覆盖安装后旧版 version.json 残留，各软件版本号不一致。
修复：在所有 kind 分支处理完之后，无条件放行归档中每一个 version.json
      （含各软件主目录的 version.json），并从 unknown 列表移除。
      这样对 Hub / OCR Pro / Finder / PLUS 等所有规范数据包统一生效。

直接修改 PyInstaller onefile 内的 PYZ 归档条目，保留其余全部字节与行为。
"""
from __future__ import annotations

import marshal
import os
import shutil
import struct
import sys
import zlib

MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE_FMT = "!8siiii64s"

NEW_PLAN_SRC = r'''
def plan_install(path, kind):
    """按归档清单生成安装白名单——只释放本产品明确包含的文件。

    在原有全部规则之外，无条件放行任意目录下的 version.json：
    版本文件是安装与升级判定的唯一权威来源，绝不能因白名单遗漏而残留旧版。
    """
    files = list_archive_files(path)
    unknown, allowed = [], []
    for f in files:
        norm = f.replace('/', '\\')
        low = norm.lower()
        parts = low.split('\\')
        leaf = parts[-1]
        if kind == 'main':
            if parts[0] == 'data':
                if len(parts) == 3 and parts[1] == 'db' and leaf.endswith('.db'):
                    allowed.append(norm)
                else:
                    unknown.append(f)
            elif leaf.endswith('.exe') and 'cathayfinder' in leaf and 'setup' not in leaf:
                allowed.append(norm)
            elif leaf == DOC_NAME.lower():
                allowed.append(norm)
            else:
                unknown.append(f)
        elif kind == 'hub':
            if leaf.startswith('_selftest') or leaf in ('cathayviewer_settings.json', 'cathayviewer_index.db', 'cathayhubsetup.exe', '7za.exe'):
                unknown.append(f)
            elif len(parts) == 1:
                if leaf.endswith('.exe') and 'cathayhub' in leaf and 'setup' not in leaf:
                    allowed.append(norm)
                elif leaf.endswith(('.md', '.bat')) and 'readme' not in leaf:
                    allowed.append(norm)
                else:
                    unknown.append(f)
            elif parts[0].startswith('_internal'):
                allowed.append(norm)
            elif parts[0] == 'config':
                allowed.append(norm)
            elif parts[0] == 'runtime':
                if parts[1] == 'filelocatorpro' or leaf in ('hub_theme.qss', 'indexes.json'):
                    allowed.append(norm)
                else:
                    unknown.append(f)
            elif parts[0] == 'shared':
                if leaf in ('filelib.py', 'path_translator.py'):
                    allowed.append(norm)
                else:
                    unknown.append(f)
            else:
                unknown.append(f)
        elif kind == 'pro':
            if leaf in ('7za.exe', 'cathayocrsetup.exe') or leaf.startswith('_selftest') or leaf.endswith(('.log', '.tmp', '.bak')):
                unknown.append(f)
            else:
                allowed.append(norm)
        else:
            if len(parts) == 3 and parts[0] == 'data' and parts[1] == 'db' and leaf in STD_DB_NAMES:
                allowed.append(norm)
            else:
                unknown.append(f)
    # 全局规则：所有 version.json 一律放行，杜绝旧版本残留
    allowed_set = set(allowed)
    for f in files:
        norm = f.replace('/', '\\')
        if norm.lower().split('\\')[-1] == 'version.json' and norm not in allowed_set:
            allowed.append(norm)
            allowed_set.add(norm)
            if f in unknown:
                unknown.remove(f)
    return (allowed, unknown)
'''


def read_archive(data: bytes):
    cpos = data.rfind(MAGIC)
    if cpos < 0:
        raise RuntimeError("不是 PyInstaller onefile 程序")
    magic, pkglen, tocoff, toclen, pyvers, pylib = struct.unpack_from(COOKIE_FMT, data, cpos)
    start = cpos + 88 - pkglen
    tocpos = start + tocoff
    entries = []
    pos = tocpos
    end = tocpos + toclen
    while pos < end:
        elen, off, clen, ulen, cflag, typ = struct.unpack_from("!iiiiBc", data, pos)
        name = data[pos + 18:pos + elen].split(b"\0", 1)[0].decode("utf-8", "replace")
        entries.append(dict(name=name, off=off, clen=clen, ulen=ulen, cflag=cflag,
                            typ=typ.decode(), elen=elen))
        pos += elen
    return dict(start=start, cpos=cpos, cookie=struct.unpack_from(COOKIE_FMT, data, cpos),
                entries=entries, tocpos=tocpos, toclen=toclen)


def build_archive(data: bytes, info: dict, new_entries: list[dict]) -> bytes:
    start = info["start"]
    # 条目区
    body = bytearray()
    toc = bytearray()
    for e in new_entries:
        name_b = e["name"].encode("utf-8") + b"\0"
        elen = e["elen"]  # 沿用原始条目长度（含 8 字节对齐 padding）
        pad = b"\0" * max(0, elen - 18 - len(name_b))
        off = len(body)
        blob = e["blob"]
        body += blob
        toc += struct.pack("!iiiiBc", elen, off, e["clen"], e["ulen"], e["cflag"],
                           e["typ"].encode()) + name_b + pad
    head = data[:start]
    tail = data[info["cpos"]:]
    magic, _pkglen, _tocoff, _toclen, pyvers, pylib = info["cookie"]
    new_pkglen = len(body) + len(toc) + 88
    new_cookie = struct.pack(COOKIE_FMT, magic, new_pkglen, len(body), len(toc), pyvers, pylib)
    return head + bytes(body) + bytes(toc) + tail[:-88] + new_cookie


def patch_pyz(pyz_bytes: bytes) -> bytes:
    if pyz_bytes[:4] != b"PYZ\0":
        raise RuntimeError("PYZ 头不对")
    toc_off = struct.unpack_from("!I", pyz_bytes, 8)[0]
    toc = marshal.loads(pyz_bytes[toc_off:])
    if "embed" not in toc:
        raise RuntimeError("PYZ 中找不到 embed 模块")
    typ, off, ln = toc["embed"]
    raw = pyz_bytes[off:off + ln]
    co = marshal.loads(zlib.decompress(raw))
    new_plan = compile(NEW_PLAN_SRC, "embed.py", "exec")
    plan_code = None
    for c in new_plan.co_consts:
        if isinstance(c, type(co)) and c.co_name == "plan_install":
            plan_code = c
            break
    if plan_code is None:
        raise RuntimeError("新 plan_install 编译失败")
    replaced = []
    consts = list(co.co_consts)
    found = False
    for i, c in enumerate(consts):
        if isinstance(c, type(co)) and c.co_name == "plan_install":
            consts[i] = plan_code
            found = True
            break
    if not found:
        raise RuntimeError("原 embed 中找不到 plan_install")
    new_co = co.replace(co_consts=tuple(consts))
    new_raw = marshal.dumps(new_co)
    new_blob = zlib.compress(new_raw, 9)
    # 重建 PYZ
    new_toc = {}
    out = bytearray(pyz_bytes[:12])
    for name in sorted(toc):
        t, o, l = toc[name]
        blob = new_blob if name == "embed" else pyz_bytes[o:o + l]
        new_toc[name] = (t, len(out), len(blob))
        out += blob
    new_toc_off = len(out)
    out += marshal.dumps(new_toc)
    struct.pack_into("!I", out, 8, new_toc_off)
    return bytes(out)


def patch_exe(src: str, dst: str):
    data = open(src, "rb").read()
    info = read_archive(data)
    entries = info["entries"]
    pyz_e = None
    for e in entries:
        if e["name"] == "PYZ.pyz":
            pyz_e = e
            break
    if pyz_e is None:
        raise RuntimeError("找不到 PYZ.pyz")
    old_pyz = data[info["start"] + pyz_e["off"]:info["start"] + pyz_e["off"] + pyz_e["clen"]]
    new_pyz = patch_pyz(old_pyz)
    new_entries = []
    for e in entries:
        ne = dict(e)
        if e is pyz_e:
            ne["blob"] = new_pyz
            ne["clen"] = len(new_pyz)
            ne["ulen"] = len(new_pyz)
            ne["cflag"] = 0
        else:
            ne["blob"] = data[info["start"] + e["off"]:info["start"] + e["off"] + e["clen"]]
        new_entries.append(ne)
    out = build_archive(data, info, new_entries)
    open(dst, "wb").write(out)
    print(f"patched: {dst} ({len(out)} bytes, PYZ {len(old_pyz)} -> {len(new_pyz)})")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("用法: python tools/patch_suite_embed.py <原全家桶.exe> [输出.exe]")
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else ((src[:-4] + "_patched.exe") if src.lower().endswith(".exe") else (src + "_patched"))
    patch_exe(src, dst)
