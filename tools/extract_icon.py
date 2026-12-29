# -*- coding: utf-8 -*-
"""从 exe 的 PE 资源中提取原始多尺寸图标，保存为标准 .ico 文件。

用法：
    python tools/extract_icon.py <源 exe> [输出 .ico]

原理：
    RT_ICON(3) 存放各尺寸的图标图像数据；RT_GROUP_ICON(14) 存放图标组清单
    （GRPICONDIR + 若干 14 字节 GRPICONDIRENTRY）。把 GRPICONDIR 转成标准
    ICONDIR（条目 16 字节）并把各图标数据依序拼接，即得可用的 .ico。
"""
from __future__ import annotations

import os
import struct
import sys

try:
    import pefile
except ImportError:  # pragma: no cover
    print("需要 pefile：pip install pefile", file=sys.stderr)
    sys.exit(2)

RT_ICON = 3
RT_GROUP_ICON = 14


def extract_icon(exe_path: str, out_path: str) -> int:
    pe = pefile.PE(exe_path, fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
    icons: dict[int, bytes] = {}
    group: bytes | None = None
    for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if entry.id == RT_ICON:
            for e1 in entry.directory.entries:
                for e2 in e1.directory.entries:
                    icons[e1.id] = pe.get_data(e2.data.struct.OffsetToData, e2.data.struct.Size)
        elif entry.id == RT_GROUP_ICON:
            for e1 in entry.directory.entries:
                for e2 in e1.directory.entries:
                    group = pe.get_data(e2.data.struct.OffsetToData, e2.data.struct.Size)
    if not group:
        raise RuntimeError("exe 里没有 RT_GROUP_ICON 资源")
    count = struct.unpack_from("<H", group, 4)[0]
    hdr = bytearray(group[:6])  # reserved(2) type(2)=1 count(2)
    blobs: list[bytes] = []
    for i in range(count):
        w, h, clr, res, planes, bits, size, nid = struct.unpack_from("<BBBBHHIH", group, 6 + i * 14)
        hdr += struct.pack("<BBBBHHII", w, h, clr, res, planes, bits, size, 0)
        blobs.append(icons[nid])
    offset = 6 + count * 16
    for j, blob in enumerate(blobs):
        struct.pack_into("<I", hdr, 6 + j * 16 + 12, offset)
        offset += len(blob)
    with open(out_path, "wb") as f:
        f.write(bytes(hdr) + b"".join(blobs))
    return count


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(src)[0] + ".ico"
    n = extract_icon(src, out)
    print(f"已提取 {n} 个尺寸的图标 -> {out}（{os.path.getsize(out)} 字节）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
