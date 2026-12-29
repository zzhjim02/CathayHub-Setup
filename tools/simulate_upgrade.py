# -*- coding: utf-8 -*-
"""无头验证「Cathay 全家桶安装程序.exe」的升级逻辑（模拟旧版已安装状态）。

验证内容：
  1) embed.plan_install 对 CathayHub 数据包放行 version.json（若给了 --hub-pkg）
  2) 旧版 CathayPLUS 1.0.0 状态下：
       - 8 个软件全部识别为已安装
       - 7 个同名目录锁定原位置
       - 带版本号的 OCR 旧目录（CathayOCR v1.3.5 Lite 轻量版）→ 规范名 CathayOCR Lite 轻量版
  3) Finder 升级（若给了 --finder-main/--finder-extra）：
       - local_files.db 保留旧内容（一律不覆盖）
       - aliyun.db / baidu_pan.db 被新版覆盖
       - 旧程序文件清理、用户文件保留

用法：
    python tools/simulate_upgrade.py [--exe <全家桶.exe>]
        [--hub-pkg <CathayHub 0.5.32 程序数据包.cathaydata>]
        [--finder-main <Finder 主数据包>] [--finder-extra <Finder 扩展数据包>]
"""
from __future__ import annotations

import argparse
import os
import shutil
import struct
import sys
import types
import marshal
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(ROOT, "assets")
DEFAULT_EXE = r"Z:\个人资料本地备份库\Cathay 全家桶安装程序.exe"


def read_archive(data: bytes):
    cpos = data.rfind(b"MEI\x0c\x0b\x0a\x0b\x0e")
    if cpos < 0:
        raise RuntimeError("不是 PyInstaller onefile 程序")
    magic, pkglen, tocoff, toclen, pyvers, pylib = struct.unpack_from("!8siiii64s", data, cpos)
    start = cpos + 88 - pkglen
    tocpos = start + tocoff
    entries = []
    pos = tocpos
    end = tocpos + toclen
    while pos < end:
        elen, off, clen, ulen, cflag, typ = struct.unpack_from("!iiiiBc", data, pos)
        name = data[pos + 18:pos + elen].split(b"\0", 1)[0].decode("utf-8", "replace")
        entries.append(dict(name=name, off=off, clen=clen, ulen=ulen, cflag=cflag,
                            typ=typ.decode("utf-8", "replace"), elen=elen))
        pos += elen
    return dict(start=start, entries=entries)


def load_modules(exe: str) -> dict:
    data = open(exe, "rb").read()
    info = read_archive(data)
    pe = next(e for e in info["entries"] if e["name"] == "PYZ.pyz")
    pyz = data[info["start"] + pe["off"]:info["start"] + pe["off"] + pe["clen"]]
    toc = marshal.loads(pyz[struct.unpack_from("!I", pyz, 8)[0]:])

    def get(name: str) -> types.ModuleType:
        t, off, ln = toc[name]
        co = marshal.loads(zlib.decompress(pyz[off:off + ln]))
        m = types.ModuleType(name)
        m.__file__ = os.path.join(ASSETS, name + ".pyc")
        sys.modules[name] = m
        exec(co, m.__dict__)
        return m

    sys._MEIPASS = ASSETS
    mods = {"embed": get("embed"), "catalog": get("catalog")}
    # 安装器模块用轻量 stub（只测 suite 的 Plan/清理逻辑，不真正安装）
    w = types.ModuleType("wizard")
    w.Selection = None
    w.InstallWorker = None
    sys.modules["wizard"] = w
    fw = types.ModuleType("finder_wizard")
    fw.INSTALL_DIR_NAME = "CathayFinder 综合性图书检索引擎"
    sys.modules["finder_wizard"] = fw
    hw = types.ModuleType("hub_wizard")
    hw.State = None
    hw.InstallWorker = None
    hw.INSTALL_DIR_NAME = "CathayHub"
    sys.modules["hub_wizard"] = hw
    mods["suite"] = get("suite")
    return mods


class FakeKey:
    def __init__(self, vals):
        self.vals = vals

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def install_fake_winreg(reg: dict):
    class FakeWinreg:
        HKEY_CURRENT_USER = 0

        def OpenKey(self, hive, sub):
            name = sub.split("\\")[-1]
            if name in reg:
                return FakeKey({"InstallLocation": reg[name]})
            raise OSError("no key")

        def QueryValueEx(self, k, name):
            if name in k.vals:
                return (k.vals[name], 1)
            raise OSError("no val")

    sys.modules["winreg"] = FakeWinreg()


def check_hub_pkg(embed, pkg: str) -> None:
    allowed, unknown = embed.plan_install(pkg, "hub")
    ok = "version.json" in [x.lower() for x in allowed]
    print(f"[hub] classify={embed.classify_archive(pkg)} allowed={len(allowed)} unknown={len(unknown)} "
          f"version.json放行={'是' if ok else '否'}")
    if not ok:
        raise AssertionError("version.json 未被放行：请先运行 tools/patch_suite_embed.py")


def check_plus_legacy(suite, root: str) -> None:
    old_names = {
        "pdg": "CathayPDG 超星PDG批量转换工具",
        "ocr": "CathayOCR v1.3.5 Lite 轻量版",
        "shelf": "CathayShelf 图书著录自动化软件",
        "dir": "CathayDir PDF横竖排识别工具",
        "extract": "CathayExtract PDF OCR文本提取软件",
        "restore": "CathayRestore TXT写回PDF软件",
        "repair": "CathayRepair PDF 损伤修复工具",
        "home": "CathayHome",
    }
    shutil.rmtree(root, ignore_errors=True)
    for v in old_names.values():
        os.makedirs(os.path.join(root, v), exist_ok=True)
    reg = {f"CathayPLUS.{k}": os.path.join(root, v) for k, v in old_names.items()}
    install_fake_winreg(reg)
    plan = suite.Plan()
    assert plan.legacy.get("ocr", "").endswith(old_names["ocr"]), f"legacy 未记录旧 OCR 目录: {plan.legacy}"
    td = plan.target_dir("ocr")
    assert td.endswith("CathayOCR Lite 轻量版"), f"OCR 目标目录不是规范名: {td}"
    for k, v in old_names.items():
        if k == "ocr":
            continue
        assert plan.target_dir(k).endswith(v), f"{k} 未锁定原目录: {plan.target_dir(k)}"
    print(f"[plus] 旧版识别 OK：8 个软件锁定；OCR 旧目录 {old_names['ocr']} -> {os.path.basename(td)}")


def check_finder_protect(suite, root: str, main_pkg: str, extra_pkg: str) -> None:
    shutil.rmtree(root, ignore_errors=True)
    d = os.path.join(root, "CathayFinder 综合性图书检索引擎")
    db = os.path.join(d, "data", "db")
    os.makedirs(db, exist_ok=True)
    for nm in ("local_files.db", "aliyun.db", "baidu_pan.db"):
        open(os.path.join(db, nm), "w", encoding="utf-8").write("OLD_" + nm)
    open(os.path.join(d, "old_extra.dll"), "wb").write(b"MZ")
    open(os.path.join(d, "user_notes.txt"), "w", encoding="utf-8").write("keep")
    install_fake_winreg({"CathayFinder": d})

    def fake_run_finder(plan, pkgs, lo, hi, on_progress, on_log, cancel_cb):
        db2 = os.path.join(plan.target_dir("finder"), "data", "db")
        os.makedirs(db2, exist_ok=True)
        for nm in ("local_files.db", "aliyun.db", "baidu_pan.db"):
            open(os.path.join(db2, nm), "w", encoding="utf-8").write("NEW_" + nm)
        on_log("模拟 finder 安装")

    suite._run_finder = fake_run_finder
    for fn in ("_run_plus", "_run_hub", "_run_pro"):
        setattr(suite, fn, lambda *a, **k: None)
    plan = suite.Plan()
    plan.checked = {"finder": True} | {k: False for k in plan.checked if k != "finder"}
    logs = []
    suite.install(plan, {"main": main_pkg, "extra": extra_pkg}, lambda p, m: None, logs.append, lambda: False)
    got_local = open(os.path.join(db, "local_files.db"), encoding="utf-8").read()
    got_ali = open(os.path.join(db, "aliyun.db"), encoding="utf-8").read()
    got_baidu = open(os.path.join(db, "baidu_pan.db"), encoding="utf-8").read()
    assert got_local == "OLD_local_files.db", f"local_files.db 被覆盖了: {got_local}"
    assert got_ali == "NEW_aliyun.db", f"aliyun.db 未覆盖: {got_ali}"
    assert got_baidu == "NEW_baidu_pan.db", f"baidu_pan.db 未覆盖: {got_baidu}"
    assert not os.path.exists(os.path.join(d, "old_extra.dll")), "旧程序文件未清理"
    assert os.path.exists(os.path.join(d, "user_notes.txt")), "用户文件被误删"
    print("[finder] local_files.db 保留；aliyun.db / baidu_pan.db 已覆盖；旧程序文件已清；用户文件保留")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=DEFAULT_EXE)
    ap.add_argument("--hub-pkg", default=r"Z:\个人资料本地备份库\CathayHub 0.5.32 程序数据包.cathaydata")
    ap.add_argument("--finder-main", default=r"Z:\个人资料本地备份库\CathayFinder 1.2.4 安装程序数据包.cathaydata")
    ap.add_argument("--finder-extra", default=r"Z:\个人资料本地备份库\CathayFinder 1.2.4 标准版安装程序扩展数据包.cathaydata")
    args = ap.parse_args()
    mods = load_modules(args.exe)
    scratch = os.path.join(ROOT, "_test", "_sim_" + str(os.getpid()))
    try:
        if os.path.isfile(args.hub_pkg):
            check_hub_pkg(mods["embed"], args.hub_pkg)
        else:
            print("[hub] 跳过：未找到数据包", args.hub_pkg)
        check_plus_legacy(mods["suite"], os.path.join(scratch, "plus"))
        if os.path.isfile(args.finder_main) and os.path.isfile(args.finder_extra):
            check_finder_protect(mods["suite"], os.path.join(scratch, "finder"), args.finder_main, args.finder_extra)
        else:
            print("[finder] 跳过：未找到 Finder 数据包")
        print("ALL OK")
        return 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
