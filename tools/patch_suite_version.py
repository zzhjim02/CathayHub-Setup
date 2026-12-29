# -*- coding: utf-8 -*-
"""修正「Cathay 全家桶安装程序.exe」内嵌模块里写死的旧版本号。

原装全家桶的 hub_wizard 模块把 CathayHub 版本号写死为 `0.5.26`：
  - 模块顶层常量 APP_VERSION（安装向导显示的版本 / 写入注册表 DisplayVersion 等）
  - InstallWorker._post 里 PowerShell 模板中写 version.json 的
    `{"app": "hub", "name": "CathayHub", "version": "0.5.26"}`

本脚本递归遍历指定模块的 code object，把字符串常量中的旧版本号替换为新版本号，
再重建 PYZ 与 PyInstaller 归档。

用法：
    python tools/patch_suite_version.py <源 exe> <输出 exe> [--module hub_wizard] [--old 0.5.26] [--new 0.5.32]

顺序（新全家桶 exe）：
    patch_suite_embed.py  →  patch_suite_legacy.py  →  patch_suite_version.py
"""
from __future__ import annotations

import argparse
import marshal
import os
import struct
import sys
import types
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_suite_embed as P  # noqa: E402


def _replace_walk(co: types.CodeType, old: str, new: str, hits: list) -> types.CodeType:
    consts = list(co.co_consts)
    changed = False
    for i, k in enumerate(consts):
        if isinstance(k, str) and old in k:
            consts[i] = k.replace(old, new)
            hits.append((co.co_name, i, k[:80]))
            changed = True
        elif isinstance(k, types.CodeType):
            nc = _replace_walk(k, old, new, hits)
            if nc is not k:
                consts[i] = nc
                changed = True
    return co.replace(co_consts=tuple(consts)) if changed else co


def patch_pyz_for_version(pyz_bytes: bytes, module: str, old: str, new: str) -> bytes:
    toc_off = struct.unpack_from("!I", pyz_bytes, 8)[0]
    toc = marshal.loads(pyz_bytes[toc_off:])
    if module not in toc:
        raise RuntimeError(f"PYZ 中找不到模块 {module}")
    typ, off, ln = toc[module]
    co = marshal.loads(zlib.decompress(pyz_bytes[off:off + ln]))
    hits: list = []
    new_co = _replace_walk(co, old, new, hits)
    if not hits:
        raise RuntimeError(f"{module} 中未找到版本号 {old}")
    new_blob = zlib.compress(marshal.dumps(new_co), 9)
    new_toc = {}
    out = bytearray(pyz_bytes[:12])
    for name in sorted(toc):
        t, o, l = toc[name]
        blob = new_blob if name == module else pyz_bytes[o:o + l]
        new_toc[name] = (t, len(out), len(blob))
        out += blob
    new_toc_off = len(out)
    out += marshal.dumps(new_toc)
    struct.pack_into("!I", out, 8, new_toc_off)
    print(f"  {module}: 替换 {len(hits)} 处 {old!r} -> {new!r}")
    for h in hits[:10]:
        print(f"    - {h[0]} const[{h[1]}]: {h[2]!r}")
    return bytes(out)


def patch_exe(src: str, dst: str, module: str, old: str, new: str) -> None:
    data = open(src, "rb").read()
    info = P.read_archive(data)
    pyz_e = next(e for e in info["entries"] if e["name"] == "PYZ.pyz")
    old_pyz = data[info["start"] + pyz_e["off"]:info["start"] + pyz_e["off"] + pyz_e["clen"]]
    new_pyz = patch_pyz_for_version(old_pyz, module, old, new)
    new_entries = []
    for e in info["entries"]:
        ne = dict(e)
        if e is pyz_e:
            ne["blob"] = new_pyz
            ne["clen"] = len(new_pyz)
            ne["ulen"] = len(new_pyz)
            ne["cflag"] = 0
        else:
            ne["blob"] = data[info["start"] + e["off"]:info["start"] + e["off"] + e["clen"]]
        new_entries.append(ne)
    out = P.build_archive(data, info, new_entries)
    open(dst, "wb").write(out)
    print(f"已生成：{dst}（{len(out)} 字节，PYZ {len(old_pyz)} -> {len(new_pyz)}）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--module", default="hub_wizard")
    ap.add_argument("--old", default="0.5.26")
    ap.add_argument("--new", default="0.5.32")
    args = ap.parse_args()
    patch_exe(args.src, args.dst, args.module, args.old, args.new)
    return 0


if __name__ == "__main__":
    sys.exit(main())
