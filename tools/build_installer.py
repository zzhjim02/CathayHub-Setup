# -*- coding: utf-8 -*-
"""把安装向导打包成单文件安装程序，并把 .cathaydata 数据包内嵌到 exe 末尾。

用法：
    python tools/build_installer.py [--pkg dist/CathayHub <版本> 程序数据包.cathaydata]

产物：
    dist/CathayHub 面向人文社科研究的全文检索与阅读工具 <版本> 一键安装.exe
        —— 单文件即可完成全新安装与无痛更新（也可与外部同名数据包并存）。
"""
from __future__ import annotations

import argparse
import os
import struct
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from installer import archive as A  # noqa: E402
from installer import constants as C  # noqa: E402

PY = sys.executable
DIST = os.path.join(_ROOT, "dist")
BUILD = os.path.join(_ROOT, "build_installer")


def build(pkg_path: str, exe_name: str = f"CathayHub 面向人文社科研究的全文检索与阅读工具 {C.VERSION} 一键安装.exe") -> str:
    pkg_path = os.path.abspath(pkg_path)
    if not os.path.isfile(pkg_path):
        raise RuntimeError(f"找不到数据包：{pkg_path}")
    if A.package_version(A.Package(pkg_path, False)) != C.VERSION:
        raise RuntimeError("数据包版本与安装程序不一致")

    base = os.path.join(DIST, "_base")
    os.makedirs(base, exist_ok=True)
    cmd = [
        PY, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onefile", "--windowed",
        "--name", "CathayHubSetupBase",
        "--add-data", os.path.join(_ROOT, "assets", C.SEVENZIP_EXE) + ";.",
        "--add-data", os.path.join(_ROOT, "version.json") + ";.",
        "--icon", os.path.join(_ROOT, "assets", "hub_icon.ico"),
        "--distpath", base,
        "--workpath", BUILD,
        "--specpath", BUILD,
        os.path.join(_ROOT, "hub_wizard.py"),
    ]
    r = subprocess.run(cmd, cwd=_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("PyInstaller 打包失败：\n" + (r.stdout + r.stderr)[-2000:])
    raw_exe = os.path.join(base, "CathayHubSetupBase.exe")
    if not os.path.isfile(raw_exe):
        raise RuntimeError(f"未生成基础 exe：{raw_exe}")

    out = os.path.join(DIST, exe_name)
    with open(raw_exe, "rb") as src, open(out, "wb") as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)
        with open(pkg_path, "rb") as pkg:
            arc_size = 0
            while True:
                chunk = pkg.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
                arc_size += len(chunk)
        dst.write(struct.pack("<Q", arc_size) + C.EMBED_MAGIC)

    off = A.locate_embedded(out)
    if off is None:
        raise RuntimeError("内嵌归档写入后校验失败")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", default=os.path.join(DIST, C.PACKAGE_NAME))
    args = ap.parse_args()
    out = build(args.pkg)
    print(f"已生成：{out}（{os.path.getsize(out) / 1048576:.1f} MB，内嵌数据包 @ {A.locate_embedded(out)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
