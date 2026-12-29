# -*- coding: utf-8 -*-
"""把 CathayHub 发行目录打成 `.cathaydata` 数据包（7z）。

用法：
    python tools/build_package.py --src "<CathayHub 0.5.32 发行目录>" --out dist/CathayHub 0.5.32 程序数据包.cathaydata

规则与安装程序白名单一致：只收程序本体、运行环境、检索组件、文档与
只读参考配置；个人数据（索引库、设置、路径映射、搜索历史）一律不进包，
运行期会变的索引模板与配置换成干净默认值。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from installer import archive as A  # noqa: E402
from installer import constants as C  # noqa: E402

DEFAULT_INDEXES_JSON = (
    '{\n'
    '  "created": [],\n'
    '  "groups": {},\n'
    '  "normal": {},\n'
    '  "off": []\n'
    '}\n'
)

# 明确不进包的个人文件（相对路径小写、反斜杠）
EXCLUDE_EXACT = {
    "cathayviewer_index.db",
    "cathayviewer_settings.json",
    r"shared\launcher.json",
    r"shared\path_mapping.json",
    r"runtime\incoming\alive.marker",
    r"_internal_search\cathaysearch.ini",
}
EXCLUDE_PREFIX = (
    r"runtime\incoming" + "\\",
    "__pycache__",
)


def find_7z() -> str:
    for p in (
        r"C:\Program Files\7-Zip\7z.exe",
        os.path.join(_ROOT, "assets", C.SEVENZIP_EXE),
        shutil.which("7z") or "",
        shutil.which("7za") or "",
    ):
        if p and os.path.isfile(p):
            return p
    raise RuntimeError("找不到 7z.exe / 7za.exe，无法打包")


def build(src: str, out: str) -> dict:
    src = os.path.abspath(src)
    out = os.path.abspath(out)
    if not os.path.isdir(src):
        raise RuntimeError(f"发行目录不存在：{src}")
    ver_file = os.path.join(src, "version.json")
    if not os.path.isfile(ver_file):
        raise RuntimeError(f"发行目录缺少 version.json：{src}")
    import json
    with open(ver_file, "r", encoding="utf-8-sig") as f:
        vj = json.load(f)
    if vj.get("version") != C.VERSION:
        raise RuntimeError(f"发行目录版本 {vj.get('version')} 与安装程序版本 {C.VERSION} 不一致")

    # 先按安装白名单过一遍（与安装程序同一套规则）
    entries: list[A.Entry] = []
    for dp, dns, fns in os.walk(src):
        dns[:] = [d for d in dns if d != "__pycache__"]
        for fn in fns:
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, src).replace("/", "\\")
            entries.append(A.Entry(rel, os.path.getsize(full), False))
    allowed, unknown = A.plan_install(entries)
    allowed_set = {x.lower() for x in allowed}

    stage = tempfile.mkdtemp(prefix="cathayhub_pkg_")
    try:
        n = 0
        skipped_personal = []
        for dp, dns, fns in os.walk(src):
            dns[:] = [d for d in dns if d != "__pycache__"]
            for fn in fns:
                full = os.path.join(dp, fn)
                rel = os.path.relpath(full, src).replace("/", "\\")
                low = rel.lower()
                if low in EXCLUDE_EXACT or any(low.startswith(p) for p in EXCLUDE_PREFIX):
                    skipped_personal.append(rel)
                    continue
                if low not in allowed_set:
                    skipped_personal.append(rel)
                    continue
                dst = os.path.join(stage, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if low == r"runtime\indexes.json":
                    # 索引组列表属于个人数据，包内放干净模板
                    with open(dst, "w", encoding="utf-8", newline="\n") as f:
                        f.write(DEFAULT_INDEXES_JSON)
                else:
                    shutil.copy2(full, dst)
                n += 1

        # 保留空的 runtime\incoming 目录（老包里就有）
        os.makedirs(os.path.join(stage, "runtime", "incoming"), exist_ok=True)

        # 必备文件检查
        for req in C.REQUIRED_FILES:
            if not os.path.isfile(os.path.join(stage, req)):
                raise RuntimeError(f"发行目录缺少必要文件：{req}")
        if not os.path.isfile(os.path.join(stage, "version.json")):
            raise RuntimeError("缺少 version.json")

        # 打包
        if os.path.exists(out):
            os.remove(out)
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        z = find_7z()
        top = sorted(os.listdir(stage))
        cmd = [z, "a", "-t7z", "-m0=lzma2", "-mx=9", "-ms=on", "-mmt=on",
               "-sccUTF-8", out, *top]
        r = subprocess.run(cmd, cwd=stage, capture_output=True)
        if r.returncode != 0:
            raise RuntimeError("7z 打包失败：" + r.stdout.decode("gbk", "replace")[-500:])
        return {
            "out": out,
            "files": n,
            "size": os.path.getsize(out),
            "skipped_personal": skipped_personal,
            "unknown": unknown,
        }
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="CathayHub 发行目录")
    ap.add_argument("--out", default=os.path.join(_ROOT, "dist", C.PACKAGE_NAME))
    args = ap.parse_args()
    info = build(args.src, args.out)
    print(f"已生成：{info['out']}")
    print(f"文件数：{info['files']}，大小：{info['size'] / 1048576:.1f} MB")
    if info["unknown"]:
        print("白名单之外（未打包）：", ", ".join(info["unknown"][:10]))
    if info["skipped_personal"]:
        print("排除的个人/运行期文件：", ", ".join(sorted(info["skipped_personal"])))
    # 复核：解包清单与白名单
    entries = A.list_entries(info["out"])
    allowed, unknown = A.plan_install(entries)
    ver = A.package_version(A.Package(info["out"], False))
    print(f"复核：归档内 {len(entries)} 项，白名单文件 {len(allowed)} 个，跳过 {len(unknown)} 个，版本 {ver}")
    if unknown:
        print("警告：包内仍有白名单外条目：", unknown[:10])
        return 1
    if ver != C.VERSION:
        print("警告：version.json 版本不符")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
