# -*- coding: utf-8 -*-
"""CathayHub 安装程序入口。

分发形态：安装程序.exe + 数据包.cathaydata（两个文件放同一文件夹）。
也支持把数据包内嵌进 exe（单文件版，由 tools/embed_package.py 追加）。

命令行：
  （无参数）        打开图形安装向导
  --selftest        自检并打印结果，返回码 0 表示全部通过
  --auto plan.json  无界面安装（自动化测试用）
  --package <路径>  显式指定数据包路径
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from installer import archive as A  # noqa: E402
from installer import constants as C  # noqa: E402
from installer import core  # noqa: E402


def self_exe() -> str:
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return os.path.abspath(__file__)


def _print(msg: str = ""):
    try:
        sys.stdout.write(msg + "\n")
        sys.stdout.flush()
    except Exception:
        pass


# ── 自检 ────────────────────────────────────────────────────

def selftest() -> int:
    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn):
        try:
            ok, detail = fn()
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
        results.append((name, bool(ok), detail))

    def c_version():
        import re
        ok = bool(re.fullmatch(r"\d+\.\d+(\.\d+){0,2}", C.VERSION)) and C.VERSION == "0.5.32"
        return ok, C.VERSION

    def c_7za():
        exe = A.sevenzip_exe()
        r = A._run([exe], timeout=20)
        return os.path.isfile(exe), exe

    def c_embedded():
        off = A.locate_embedded(self_exe())
        return True, ("内嵌归档 @%d" % off) if off is not None else "外置数据包模式"

    def c_package():
        pkg = A.find_package(self_exe())
        if not pkg:
            return False, "同目录未找到可用的 .cathaydata 数据包"
        try:
            ver = A.package_version(pkg)
            entries = A.list_entries(pkg.path)
            allowed, unknown = A.plan_install(entries)
            low = {x.lower() for x in allowed}
            miss = [f for f in C.REQUIRED_FILES if f.lower() not in low]
            if ver != C.VERSION:
                return False, f"版本不匹配：{ver}"
            if miss:
                return False, "缺少：" + ", ".join(miss)
            return True, f"{len(allowed)} 个文件，跳过 {len(unknown)} 个"
        finally:
            pkg.cleanup()

    def c_theme():
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from installer import theme
        app = QApplication.instance() or QApplication([])
        pm = theme.make_watermark(640)
        ok = (not pm.isNull()) and pm.width() == 250 and pm.height() == 640 and ("#0F6169" in theme.qss())
        return ok, f"watermark {pm.width()}x{pm.height()}"

    def c_core():
        ok = core.ps_reg_path(C.REG_KEY) == "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\CathayHub"
        ver, loc = core.detect_installed()
        return ok, f"已安装：{ver or '无'} {loc}"

    check("版本号常量", c_version)
    check("7za 解压组件", c_7za)
    check("内嵌归档检测", c_embedded)
    check("安装数据包", c_package)
    check("界面主题与资源", c_theme)
    check("注册表与已安装检测", c_core)

    bad = 0
    for i, (name, ok, detail) in enumerate(results, 1):
        mark = "OK" if ok else "FAIL"
        if not ok:
            bad += 1
        _print(f"[{i}/{len(results)}] {name} ... {mark}  ({detail})")
    _print("selftest: " + ("ALL OK" if bad == 0 else f"{bad} FAILED"))
    return 0 if bad == 0 else 1


# ── 无界面自动安装（测试 / 批量部署） ───────────────────────

def auto_run(plan_file: str) -> int:
    try:
        with open(plan_file, "r", encoding="utf-8-sig") as f:
            plan = json.load(f)
    except Exception as e:  # noqa: BLE001
        _print(f"读取 plan 失败：{e}")
        return 2
    result_file = plan.get("result_file")
    log_file = plan.get("log_file")

    def write_result(res: dict):
        if result_file:
            try:
                with open(result_file, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=2)
            except OSError:
                pass

    pkg, opts = core.auto_plan_defaults(self_exe(), plan)
    if pkg is None:
        msg = "找不到可用的安装数据包"
        _print(msg)
        write_result({"ok": False, "error": msg})
        return 2

    logs: list[str] = []

    def log(msg: str):
        logs.append(msg)
        _print("[log] " + msg)

    def progress(pct: float, msg: str):
        _print(f"[{int(pct):3d}%] {msg}")

    try:
        res = core.install(pkg, opts, progress=progress, log=log)
    except Exception as e:  # noqa: BLE001
        res = core.InstallResult(ok=False, error=str(e), target=opts.target)
    data = dataclasses.asdict(res)
    data["logs"] = logs
    if log_file:
        try:
            with open(log_file, "w", encoding="utf-8") as f:
                f.write("\n".join(logs) + "\n")
        except OSError:
            pass
    write_result(data)
    _print("RESULT: " + json.dumps({k: v for k, v in data.items() if k != "logs"}, ensure_ascii=False))
    return 0 if res.ok else 1


# ── 图形安装向导 ────────────────────────────────────────────

def _missing_package_text() -> str:
    exe_name = os.path.basename(self_exe())
    return (
        "缺少数据包，安装程序无法继续，即将退出。\n\n"
        "请按以下步骤解决：\n"
        f"1. 数据包原文件名是「{C.PACKAGE_NAME}」（约 200MB），"
        "请确认它和安装程序在同一个文件夹内。\n"
        "2. 数据包可以改名字，但请保留 .cathaydata 扩展名；不要把它移出安装程序所在的文件夹。\n"
        "3. 如果数据包被压缩成了 zip / rar / 7z，请先解压出来，让 .cathaydata 文件直接放在安装程序旁边。\n"
        "4. 若数据包丢失、损坏或被杀毒软件删除，请重新下载完整的安装包。\n\n"
        "本文件夹中应同时存在这两个文件：\n"
        f"  · {exe_name}\n  · {C.PACKAGE_NAME}\n"
        "（数据包是安装专用数据文件，请勿解压；安装完成后可删除。）"
    )


def gui_main(pkg_path: str | None = None) -> int:
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from installer import theme
    from installer.wizard import SetupContext, Wizard

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(theme.qss())

    try:
        pkg = A.find_package(self_exe(), pkg_path)
    except Exception as e:  # noqa: BLE001
        QMessageBox.critical(None, C.APP_TITLE, f"读取安装数据包失败：\n{e}")
        return 1
    if not pkg:
        QMessageBox.critical(None, C.APP_TITLE, _missing_package_text())
        return 1

    try:
        ctx = SetupContext(pkg)
    except Exception as e:  # noqa: BLE001
        QMessageBox.critical(None, C.APP_TITLE, f"安装数据包无法读取或已损坏：\n{e}")
        return 1

    if ctx.version and ctx.version != C.VERSION:
        QMessageBox.critical(
            None, C.APP_TITLE,
            f"数据包版本是 {ctx.version}，与本安装程序 {C.VERSION} 不匹配。\n\n"
            f"请使用配套的「{C.PACKAGE_NAME}」，或下载完整的 0.5.32 安装包。"
        )
        return 1
    low = {x.lower() for x in ctx.allowed}
    if any(f.lower() not in low for f in C.REQUIRED_FILES):
        QMessageBox.critical(
            None, C.APP_TITLE,
            "安装数据内容异常：里面找不到 CathayHub 工具主程序。\n"
            "为避免把不明文件装进电脑，安装已中止。\n"
            "请确认安装程序来自原始发布，或重新下载完整的安装包。"
        )
        return 1

    w = Wizard(ctx)
    w.show()
    return app.exec()


def main() -> int:
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()
    if "--auto" in args:
        i = args.index("--auto")
        if i + 1 >= len(args):
            _print("用法: --auto plan.json")
            return 2
        return auto_run(args[i + 1])
    pkg_path = None
    if "--package" in args:
        j = args.index("--package")
        if j + 1 < len(args):
            pkg_path = args[j + 1]
    return gui_main(pkg_path)


if __name__ == "__main__":
    sys.exit(main())
