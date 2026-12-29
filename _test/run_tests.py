# -*- coding: utf-8 -*-
"""CathayHub 0.5.32 安装程序端到端测试（文件层面）。

注册表测试键由 PowerShell 在外部单独设置与检查，本脚本只做目录准备、
调用安装程序、核对文件结果。用法：
    python _test/run_tests.py fresh|upgrade|rollback|relocate
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
import glob as _glob
_pkgs = sorted(_glob.glob(os.path.join(ROOT, "dist", "CathayHub * 程序数据包.cathaydata")))
PKG = os.environ.get("CATHAY_PKG") or (_pkgs[-1] if _pkgs else "")
OLD_PKG = os.path.join(TESTS, "old_526.cathaydata")
# 交付目录（绿色版）不写死：用环境变量 CATHAY_DELIVERY 指定；未设时跳过与交付目录比对的断言
DELIVERY = os.environ.get("CATHAY_DELIVERY", "")
PY = sys.executable
SEVENZIP = os.path.join(ROOT, "assets", "7za.exe")
try:
    PKG_VER = json.load(open(os.path.join(ROOT, "version.json"), encoding="utf-8"))["version"]
except Exception:
    PKG_VER = ""


def md5(p: str) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def rm(path: str):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


def extract_old(dest: str):
    r = subprocess.run([SEVENZIP, "x", "-y", "-o" + dest, OLD_PKG], capture_output=True)
    assert r.returncode == 0, r.stdout.decode("gbk", "replace")[-500:]


def write_sentinels(target: str) -> dict:
    files = {
        "cathayviewer_settings.json": '{"sentinel": "settings-v526"}\n',
        "cathayviewer_index.db": "SQLITE-SENTINEL-SIM\n",
        r"shared\launcher.json": '{"sentinel": "launcher-v526"}\n',
        r"shared\path_mapping.json": '{"sentinel": "mapping-v526"}\n',
        r"config\person_alias.csv": "姓名,别名\n张三,張三\n",
        r"runtime\indexes.json": '{"sentinel": "indexes-v526"}\n',
        r"_internal_search\cathaysearch.ini": "[General]\nword=私人检索词\n",
        r"_internal_viewer\config\person_alias.csv": "姓名,别名\n李四,李四\n",
        r"_internal_viewer\config\publishers.csv": "出版者\n商务印书馆\n",
        "我的笔记.txt": "用户额外放的文件，不能动\n",
    }
    for rel, content in files.items():
        p = os.path.join(target, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
    return files


def check_sentinels(target: str, files: dict):
    for rel, content in files.items():
        p = os.path.join(target, rel)
        assert os.path.isfile(p), f"个人文件丢失：{rel}"
        got = open(p, "r", encoding="utf-8").read()
        assert got == content, f"个人文件内容被改动：{rel} -> {got[:80]!r}"


def auto(plan: dict, name: str, expect_ok: bool = True) -> dict:
    pf = os.path.join(TESTS, "plan_" + name + ".json")
    rf = os.path.join(TESTS, "res_" + name + ".json")
    plan["result_file"] = rf
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    rm(rf)
    r = subprocess.run([PY, os.path.join(ROOT, "hub_wizard.py"), "--auto", pf],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if not os.path.isfile(rf):
        raise AssertionError(f"[{name}] 没生成结果文件：\n{r.stdout[-1500:]}\n{r.stderr[-1000:]}")
    res = json.load(open(rf, encoding="utf-8"))
    if expect_ok and not res["ok"]:
        raise AssertionError(f"[{name}] 安装失败：{res['error']}\n{r.stdout[-1500:]}")
    if not expect_ok and res["ok"]:
        raise AssertionError(f"[{name}] 预期失败却成功了")
    print(f"[{name}] {'OK' if res['ok'] else 'ROLLBACK'}  "
          f"{res['file_count']} 文件 / {res['seconds']:.1f}s / "
          f"preserved={len(res['preserved'])} / error={res['error'][:60]}")
    return res


def prep_old(target: str) -> dict:
    rm(os.path.dirname(target))
    extract_old(target)
    sentinels = write_sentinels(target)
    # 旧版独有的程序文件：升级时应当被清掉，失败回滚时应当恢复
    ob = os.path.join(target, r"_internal_viewer\obsolete_526.dll")
    with open(ob, "w", encoding="ascii") as f:
        f.write("OLD-PROGRAM-FILE")
    with open(os.path.join(target, "version.json"), "w", encoding="utf-8") as f:
        f.write('{"app": "hub", "name": "CathayHub", "version": "0.5.26"}')
    return sentinels


def phase_fresh():
    root = os.path.join(TESTS, "fresh_root")
    rm(root)
    res = auto({"hub_package": PKG, "install_root": root,
                "reg_key": r"HKCU\Software\CathaySetupTest\Fresh",
                "opt_desktop": False, "opt_startmenu": False, "opt_launch": False}, "fresh")
    t = res["target"]
    assert json.load(open(os.path.join(t, "version.json"), encoding="utf-8"))["version"] == PKG_VER
    if DELIVERY:
        assert md5(os.path.join(t, "CathayHub Viewer 学术书库阅读工具.exe")) == \
               md5(os.path.join(DELIVERY, "CathayHub Viewer 学术书库阅读工具.exe"))
        assert md5(os.path.join(t, "CathayHub Search 学术书库搜索工具.exe")) == \
               md5(os.path.join(DELIVERY, "CathayHub Search 学术书库搜索工具.exe"))
    assert os.path.isfile(os.path.join(root, "CathayHub 卸载", "uninstall.ps1"))
    assert not res["relocated_from"], "全新安装不应迁移真实旧版"
    print("[fresh] 版本/主程序/卸载脚本：OK")


def phase_upgrade():
    root = os.path.join(TESTS, "upgrade_root")
    target = os.path.join(root, "CathayHub")
    sentinels = prep_old(target)
    res = auto({"hub_package": PKG, "install_root": root,
                "reg_key": r"HKCU\Software\CathaySetupTest\Upgrade",
                "opt_desktop": False, "opt_startmenu": False, "opt_launch": False}, "upgrade")
    assert res["target"] == target
    assert json.load(open(os.path.join(target, "version.json"), encoding="utf-8"))["version"] == PKG_VER
    if DELIVERY:
        assert md5(os.path.join(target, "CathayHub Viewer 学术书库阅读工具.exe")) == \
               md5(os.path.join(DELIVERY, "CathayHub Viewer 学术书库阅读工具.exe"))
    assert len(res["preserved"]) >= 8, f"保留项偏少：{res['preserved']}"
    check_sentinels(target, sentinels)
    assert not os.path.exists(os.path.join(target, r"_internal_viewer\obsolete_526.dll")), \
        "旧版独有程序文件应被卸载清理"
    assert os.path.isfile(os.path.join(root, "CathayHub 卸载", "uninstall.ps1"))
    print("[upgrade] 先卸载旧版 + 个人数据保留：OK")


def phase_rollback():
    root = os.path.join(TESTS, "rollback_root")
    target = os.path.join(root, "CathayHub")
    sentinels = prep_old(target)
    old_un = os.path.join(root, "CathayHub 卸载", "uninstall.ps1")
    os.makedirs(os.path.dirname(old_un), exist_ok=True)
    with open(old_un, "w", encoding="utf-8-sig") as f:
        f.write("# old uninstaller sentinel\n")
    res = auto({"hub_package": PKG, "install_root": root,
                "reg_key": r"HKCU\Software\CathaySetupTest\Rollback",
                "fault_at": "post",
                "opt_desktop": False, "opt_startmenu": False, "opt_launch": False},
               "rollback", expect_ok=False)
    assert "测试注入" in res["error"]
    assert json.load(open(os.path.join(target, "version.json"), encoding="utf-8"))["version"] == "0.5.26"
    assert os.path.getsize(os.path.join(target, "CathayHub Viewer 学术书库阅读工具.exe")) == 5496009
    check_sentinels(target, sentinels)
    assert open(os.path.join(target, r"_internal_viewer\obsolete_526.dll"), encoding="ascii").read() == "OLD-PROGRAM-FILE"
    assert open(old_un, encoding="utf-8-sig").read() == "# old uninstaller sentinel\n"
    print("[rollback] 0.5.26 文件/个人数据/卸载脚本全部恢复：OK")


def phase_relocate():
    old_root = os.path.join(TESTS, "old_root")
    new_root = os.path.join(TESTS, "new_root")
    rm(new_root)
    old_target = os.path.join(old_root, "CathayHub")
    sentinels = prep_old(old_target)
    res = auto({"hub_package": PKG, "install_root": new_root,
                "reg_key": r"HKCU\Software\CathaySetupTest\Relocate",
                "opt_desktop": False, "opt_startmenu": False, "opt_launch": False}, "relocate")
    t = res["target"]
    assert res["relocated_from"] == old_target
    assert not os.path.isdir(old_target), "换目录成功后应清理旧程序目录"
    assert json.load(open(os.path.join(t, "version.json"), encoding="utf-8"))["version"] == PKG_VER
    check_sentinels(t, sentinels)
    print("[relocate] 个人数据迁移 + 旧目录清理：OK")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "fresh"
    {"fresh": phase_fresh, "upgrade": phase_upgrade,
     "rollback": phase_rollback, "relocate": phase_relocate}[which]()
