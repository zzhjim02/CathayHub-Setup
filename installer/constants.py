# -*- coding: utf-8 -*-
"""CathayHub 安装程序的固定配置。

只放"和版本一起走"的常量：产品名、版本号、目录约定、白名单规则。
安装逻辑在 core.py，界面在 wizard.py。
"""
from __future__ import annotations

import json
import os
import sys


def _load_version() -> str:
    """版本号唯一来源：version.json（禁止在代码里写死版本号）。"""
    cands = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        cands.append(os.path.join(meipass, "version.json"))
    here = os.path.dirname(os.path.abspath(__file__))
    cands += [
        os.path.join(here, "version.json"),
        os.path.join(os.path.dirname(here), "version.json"),
        os.path.join(os.getcwd(), "version.json"),
    ]
    for p in cands:
        if p and os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    v = str(json.load(f).get("version") or "").strip()
                if v:
                    return v
            except Exception:
                pass
    raise RuntimeError("找不到 version.json：版本号必须来自 version.json，禁止写死")


# ── 产品身份 ────────────────────────────────────────────────
APP_ID = "hub"
VERSION = _load_version()
APP_TITLE = "CathayHub 安装"
DISPLAY_NAME = "CathayHub 学术书库工具"
PUBLISHER = "Cathay"
INSTALL_DIR_NAME = "CathayHub"
UNINSTALL_DIR_NAME = "CathayHub 卸载"
UNINSTALL_BAT_NAME = "卸载 CathayHub.bat"
UNINSTALL_PS1_NAME = "uninstall.ps1"

# 旧版安装程序写入的卸载注册表位置（HKCU，无需管理员）
REG_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\CathayHub"

# ── 数据包 ──────────────────────────────────────────────────
DATA_EXT = ".cathaydata"
PACKAGE_NAME = f"CathayHub {VERSION} 程序数据包{DATA_EXT}"
EMBED_MAGIC = b"CATHAYEMBED\x00\x00\x00\x00\x00"
EMBED_TRAILER = 24          # 8 字节归档长度（小端 u64）+ 16 字节 MAGIC
SEVENZIP_SIG = b"7z\xbc\xaf\x27\x1c"
SEVENZIP_EXE = "7za.exe"

# ── 可执行文件与快捷方式 ────────────────────────────────────
LAUNCHER_EXE = "CathayHub Launcher 统一入口.exe"
DESKTOP_LNK = "CathayHub.lnk"
START_MENU_GROUP = "Cathay 系列"
# (目标 exe, 开始菜单快捷方式名)
TOOL_EXES = [
    (LAUNCHER_EXE, "CathayHub 统一入口.lnk"),
    ("CathayHub Viewer 学术书库阅读工具.exe", "CathayHub 学术书库阅读工具.lnk"),
    ("CathayHub Search 学术书库搜索工具.exe", "CathayHub 学术书库搜索工具.lnk"),
    ("CathayHub Indexer 学术索引管理工具.exe", "CathayHub 学术索引管理工具.lnk"),
]

# 安装后必须存在的核心程序（用于校验数据包是否完整）
REQUIRED_FILES = [LAUNCHER_EXE] + [exe for exe, _ in TOOL_EXES[1:]]
REQUIRED_DIRS = ["_internal_launcher", "_internal_viewer", "_internal_search", "_internal_indexer"]

# ── 默认安装根目录 ──────────────────────────────────────────
# 旧版习惯装在 D:\Program Files\CathayHub；没有 D: 盘时退回当前用户的
# Programs 目录（不需要管理员权限，纯净系统也能直接装）。
LEGACY_DEFAULT_ROOT = r"D:\Program Files"

# ── 个人数据 / 个人设置：升级与重装时永远保留现有内容 ───────
# 键为小写、反斜杠分隔的相对路径。
USER_KEEP = {
    "cathayviewer_settings.json",
    "cathayviewer_index.db",
    r"shared\launcher.json",
    r"shared\path_mapping.json",
    r"config\person_alias.csv",
    r"config\publishers.csv",
    r"config\shelf_settings_readonly_ref.json",
    r"runtime\indexes.json",
    r"_internal_search\cathaysearch.ini",
    r"_internal_search\cathaysearch\config\person_alias.csv",
    r"_internal_search\cathaysearch\config\publishers.csv",
    r"_internal_viewer\config\person_alias.csv",
    r"_internal_viewer\config\publishers.csv",
    r"_internal_viewer\config\shelf_settings_readonly_ref.json",
}

# 换目录安装（从旧位置迁到新位置）时需要带走的个人文件
MIGRATE_FILES = [
    "cathayviewer_settings.json",
    "cathayviewer_index.db",
    r"shared\launcher.json",
    r"shared\path_mapping.json",
    r"config\person_alias.csv",
    r"config\publishers.csv",
    r"config\shelf_settings_readonly_ref.json",
    r"runtime\indexes.json",
    r"_internal_search\cathaysearch.ini",
    r"_internal_search\cathaysearch\config\person_alias.csv",
    r"_internal_search\cathaysearch\config\publishers.csv",
    r"_internal_viewer\config\person_alias.csv",
    r"_internal_viewer\config\publishers.csv",
    r"_internal_viewer\config\shelf_settings_readonly_ref.json",
]


def default_install_root() -> str:
    """默认安装根目录：旧版装在 D:\\Program Files，没 D 盘就用用户目录。"""
    if os.path.isdir("D:\\"):
        return LEGACY_DEFAULT_ROOT
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(local, "Programs")


def target_dir_for(root: str) -> str:
    """用户在向导里选的是"安装根目录"，实际落到 <root>\\CathayHub。"""
    return os.path.join(root, INSTALL_DIR_NAME)
