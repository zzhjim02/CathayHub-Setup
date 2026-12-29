# -*- coding: utf-8 -*-
"""CathayHub 安装向导界面（PyQt6）。

页面顺序：0 欢迎 → 1 安装位置 → 2 附加选项 → 3 安装进度 → 4 完成
"""
from __future__ import annotations

import os

from PyQt6.QtCore import QProcess, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout,
    QWizard, QWizardPage,
)

from . import archive as A
from . import constants as C
from . import core
from . import theme


class SetupContext:
    """向导启动时一次性收集好的安装上下文。"""

    def __init__(self, pkg: A.Package):
        self.pkg = pkg
        self.entries = A.list_entries(pkg.path)
        self.allowed, self.unknown = A.plan_install(self.entries)
        self.version = A.package_version(pkg)
        self.n_files, self.total_bytes = A.stats(self.entries, self.allowed)
        self.embedded = pkg.embedded
        self.old_ver, self.old_loc = core.detect_installed(C.REG_KEY)

    @property
    def pkg_name(self) -> str:
        if self.embedded:
            return "（数据包已内嵌在安装程序中）"
        return os.path.basename(self.pkg.path)

    def default_root(self) -> str:
        """默认安装根目录：已装过旧版就沿用旧版所在根目录，便于原地更新。"""
        if self.old_loc:
            parent = os.path.dirname(os.path.normpath(self.old_loc))
            if parent and len(parent) > 3:
                return parent
        return C.default_install_root()

    def target_default(self) -> str:
        return C.target_dir_for(self.default_root())


def _label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    if wrap:
        lab.setWordWrap(True)
    return lab


def _card(inner_layout: QVBoxLayout, object_name: str = "Card") -> QFrame:
    f = QFrame()
    f.setObjectName(object_name)
    lay = QVBoxLayout(f)
    lay.setContentsMargins(18, 14, 18, 14)
    lay.setSpacing(6)
    inner_layout.addWidget(f)
    return f


class WelcomePage(QWizardPage):
    def __init__(self, ctx: SetupContext):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 28, 34, 18)
        lay.setSpacing(12)

        lay.addWidget(_label("欢迎使用 CathayHub 安装程序", "Title"))
        lay.addWidget(_label(f"版本 {C.VERSION}  ·  学术书库浏览、搜索与阅读工具", "Subtitle"))
        lay.addSpacing(6)

        if ctx.old_loc:
            up = QFrame()
            up.setObjectName("UpgradeCard")
            ul = QVBoxLayout(up)
            ul.setContentsMargins(18, 14, 18, 14)
            ul.setSpacing(4)
            old_v = ctx.old_ver or "旧版本"
            ul.addWidget(_label(f"检测到本机已安装 {old_v}", "CardTitle"))
            if core._same_path(ctx.old_loc, ctx.target_default()):
                body = f"本次将覆盖更新到 {C.VERSION}，原有索引库、阅读设置、别名表与路径映射全部保留。"
            else:
                body = (f"原安装位置：{ctx.old_loc}\n"
                        f"本次将更新到 {C.VERSION}，并自动把个人数据迁移到新位置。")
            lab = _label(body, "WarnCard", wrap=True)
            ul.addWidget(lab)
            lay.addWidget(up)

        # 数据包信息卡
        holder = QVBoxLayout()
        f = _card(holder)
        fl = f.layout()
        fl.addWidget(_label("安装数据包", "CardTitle"))
        fl.addWidget(_label(f"{ctx.pkg_name}  ·  {ctx.n_files} 个文件，约 {ctx.total_bytes / 1048576:.0f} MB",
                            "CardBody", wrap=True))
        lay.addLayout(holder)

        # 将安装的内容
        holder2 = QVBoxLayout()
        f2 = _card(holder2)
        fl2 = f2.layout()
        fl2.addWidget(_label("将安装到您的电脑", "CardTitle"))
        for line in (
            "· 四个工具：统一入口、阅读工具、搜索工具、索引管理工具",
            "· 运行环境与检索组件（内嵌 Python / Qt、FileLocator Pro）",
            "· 使用指南与文件关联脚本",
            "· 个人数据（索引库、设置、别名表）会保留，不会被覆盖或删除",
        ):
            fl2.addWidget(_label(line, "CardBody", wrap=True))
        lay.addLayout(holder2)

        lay.addStretch(1)
        lay.addWidget(_label("点击「下一步」继续。", "Muted"))


class PathPage(QWizardPage):
    def __init__(self, ctx: SetupContext):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 28, 34, 18)
        lay.setSpacing(12)

        lay.addWidget(_label("选择安装位置", "Title"))
        lay.addWidget(_label("CathayHub 将安装到下面这个根目录下的 CathayHub 文件夹：", "Subtitle"))
        lay.addSpacing(4)

        row = QHBoxLayout()
        self.edit = QLineEdit(ctx.default_root())
        self.edit.setMinimumHeight(34)
        self.btn = QPushButton("浏览…")
        self.btn.setMinimumHeight(34)
        self.btn.clicked.connect(self._browse)
        row.addWidget(self.edit, 1)
        row.addWidget(self.btn)
        lay.addLayout(row)

        self.lbl_target = _label("", "CardBody", wrap=True)
        lay.addWidget(self.lbl_target)

        self.lbl_note = _label("", "Muted", wrap=True)
        lay.addWidget(self.lbl_note)

        self.edit.textChanged.connect(self._refresh)
        self._refresh(self.edit.text())

    def initializePage(self):
        if not self.edit.text().strip():
            self.edit.setText(self.ctx.default_root())
        self._refresh(self.edit.text())

    def _refresh(self, text: str):
        root = self._clean(text)
        self.lbl_target.setText(f"安装目录：{C.target_dir_for(root) if root else '（请填写路径）'}")
        if self.ctx.old_loc and root and not core._same_path(C.target_dir_for(root), self.ctx.old_loc):
            self.lbl_note.setText(
                f"检测到旧版本在 {self.ctx.old_loc}，安装完成后会把个人数据迁移到新目录，并清理旧程序目录。")
        else:
            self.lbl_note.setText("更新安装不会改动索引库与个人设置；安装不需要管理员权限。")

    @staticmethod
    def _clean(text: str) -> str:
        return text.strip().strip('"').rstrip("\\/")

    def _browse(self):
        start = self._clean(self.edit.text()) or C.default_install_root()
        d = QFileDialog.getExistingDirectory(self, "选择安装根目录", start)
        if d:
            self.edit.setText(d)

    def validatePage(self) -> bool:
        root = self._clean(self.edit.text())
        if not root:
            QMessageBox.warning(self, C.APP_TITLE, "请填写安装路径。")
            return False
        # 必须是绝对路径（C:\... 或 \\server\share）
        ok_abs = (len(root) >= 3 and root[1] == ":" and root[2] in "\\/") or root.startswith("\\\\")
        if not ok_abs:
            QMessageBox.warning(self, C.APP_TITLE, "请填写完整的绝对路径，例如 D:\\Program Files。")
            return False
        bad = '<>:"|?*'
        if any(ch in bad for ch in root[2:]):
            QMessageBox.warning(self, C.APP_TITLE, "路径里含有非法字符，请重新填写。")
            return False
        # 不能直接装在盘符根目录
        if len(root) <= 3:
            QMessageBox.warning(self, C.APP_TITLE, "请不要直接装在磁盘根目录，换一个文件夹。")
            return False
        # 检查最近一级存在的父目录是否可写
        probe = root
        while probe and not os.path.isdir(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        if not probe or not os.path.isdir(probe):
            QMessageBox.warning(self, C.APP_TITLE, "找不到这个位置，请检查磁盘或路径是否正确。")
            return False
        if not os.access(probe, os.W_OK):
            QMessageBox.warning(self, C.APP_TITLE,
                                f"没有写入权限：{probe}\n请换一个当前用户可写的目录。")
            return False
        self.ctx.chosen_root = root
        return True


class OptionsPage(QWizardPage):
    def __init__(self, ctx: SetupContext):
        super().__init__()
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 28, 34, 18)
        lay.setSpacing(12)

        lay.addWidget(_label("附加安装选项", "Title"))
        lay.addWidget(_label("下面这些都可以之后再改，不影响程序使用。", "Subtitle"))
        lay.addSpacing(6)

        holder = QVBoxLayout()
        f = _card(holder)
        fl = f.layout()
        fl.setSpacing(10)
        self.cb_desktop = QCheckBox("创建桌面快捷方式（CathayHub）")
        self.cb_desktop.setChecked(True)
        self.cb_startmenu = QCheckBox("在开始菜单「Cathay 系列」中添加四个工具的快捷方式")
        self.cb_startmenu.setChecked(True)
        self.cb_uninstall = QCheckBox("创建卸载程序（必选）")
        self.cb_uninstall.setChecked(True)
        self.cb_uninstall.setEnabled(False)
        self.cb_launch = QCheckBox("安装完成后启动 CathayHub 统一入口")
        self.cb_launch.setChecked(True)
        for w in (self.cb_desktop, self.cb_startmenu, self.cb_uninstall, self.cb_launch):
            fl.addWidget(w)
        lay.addLayout(holder)

        lay.addWidget(_label("升级安装时，快捷方式会指向新版本位置；卸载程序也会同步更新。", "Muted", wrap=True))
        lay.addStretch(1)

    def options(self) -> dict:
        return {
            "opt_desktop": self.cb_desktop.isChecked(),
            "opt_startmenu": self.cb_startmenu.isChecked(),
            "opt_uninstall": True,
            "opt_launch": self.cb_launch.isChecked(),
        }


class InstallWorker(QThread):
    sig_progress = pyqtSignal(int, str)
    sig_log = pyqtSignal(str)
    sig_done = pyqtSignal(bool, str)

    def __init__(self, ctx: SetupContext, opts: core.InstallOptions):
        super().__init__()
        self.ctx = ctx
        self.opts = opts
        self._cancel = False
        self.result: core.InstallResult | None = None

    def cancel(self):
        self._cancel = True

    def run(self):
        inst = core.Installer(
            self.ctx.pkg, self.opts,
            progress=lambda pct, msg: self.sig_progress.emit(int(pct), msg),
            log=lambda m: self.sig_log.emit(m),
            cancel=lambda: self._cancel,
        )
        res = inst.run()
        self.result = res
        if res.ok:
            self.sig_done.emit(True, "")
        elif res.cancelled:
            self.sig_done.emit(False, "CANCELLED")
        else:
            self.sig_done.emit(False, res.error)


class ProgressPage(QWizardPage):
    def __init__(self, ctx: SetupContext):
        super().__init__()
        self.ctx = ctx
        self.worker: InstallWorker | None = None
        self.result: core.InstallResult | None = None
        self._started = False
        self._finished = False
        self._ok = False
        self._cancelled_by_user = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 28, 34, 18)
        lay.setSpacing(12)

        lay.addWidget(_label(f"正在安装 CathayHub {C.VERSION}", "Title"))
        self.status = _label("准备安装…", "Subtitle")
        lay.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setMinimumHeight(20)
        lay.addWidget(self.bar)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(240)
        lay.addWidget(self.log, 1)

        self.lbl_note = _label("安装期间可以离开本页；点「取消」会完整回滚，不会留下半成品。", "Muted", wrap=True)
        lay.addWidget(self.lbl_note)

    def initializePage(self):
        if not self._started:
            self._started = True
            QTimer.singleShot(150, self._start)

    def _start(self):
        if self.worker is not None:
            return
        opts = core.InstallOptions(
            install_root=self.ctx.chosen_root or self.ctx.default_root(),
            **self.wizard().options_page.options(),
            reg_key=C.REG_KEY,
        )
        self.worker = InstallWorker(self.ctx, opts)
        self.worker.sig_progress.connect(self._on_progress)
        self.worker.sig_log.connect(self._on_log)
        self.worker.sig_done.connect(self._on_done)
        self.worker.start()

    def _on_progress(self, pct: int, msg: str):
        self.bar.setValue(max(0, min(100, pct)))
        if msg:
            self.status.setText(msg)

    def _on_log(self, line: str):
        self.log.appendPlainText(line)
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _on_done(self, ok: bool, err: str):
        self._finished = True
        self.result = self.worker.result if self.worker else None
        if ok:
            self._ok = True
            self.bar.setValue(100)
            self.status.setText("安装完成")
            self.completeChanged.emit()
            QTimer.singleShot(350, self._auto_next)
            return
        if err == "CANCELLED":
            self._ok = False
            self.status.setText("安装已取消")
            QMessageBox.information(self, C.APP_TITLE,
                                    "安装已取消，本次释放的文件已全部清理，安装前的状态没有改变。")
            self.wizard().close_after_failure()
            return
        self._ok = False
        self.status.setText("安装失败")
        QMessageBox.critical(self, C.APP_TITLE,
                             f"安装未能完成：\n\n{err}\n\n"
                             "本次释放的文件已回滚，已安装的旧版本不受影响。")
        self.wizard().close_after_failure()

    def _auto_next(self):
        if self._ok and self.wizard():
            self.wizard().next()

    def isComplete(self) -> bool:
        return self._ok

    def validatePage(self) -> bool:
        return self._ok

    def cancel_install(self):
        if self.worker and self.worker.isRunning():
            self._cancelled_by_user = True
            self.status.setText("正在取消并清理已释放的文件，请稍候…")
            self.log.appendPlainText("用户取消安装，正在清理…")
            self.worker.cancel()


class FinishPage(QWizardPage):
    def __init__(self, ctx: SetupContext):
        super().__init__()
        self.ctx = ctx
        self._launch = False
        self._target = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 28, 34, 18)
        lay.setSpacing(12)

        lay.addWidget(_label("CathayHub 安装完成", "Title"))
        self.sub = _label(f"版本 {C.VERSION} 已就绪。", "Subtitle")
        lay.addWidget(self.sub)
        lay.addSpacing(8)

        holder = QVBoxLayout()
        f = _card(holder)
        fl = f.layout()
        fl.addWidget(_label("安装摘要", "CardTitle"))
        self.lbl_target = _label("", "CardBody", wrap=True)
        self.lbl_extra = _label("", "CardBody", wrap=True)
        fl.addWidget(self.lbl_target)
        fl.addWidget(self.lbl_extra)
        lay.addLayout(holder)

        holder2 = QVBoxLayout()
        f2 = _card(holder2)
        fl2 = f2.layout()
        fl2.addWidget(_label("怎么开始用", "CardTitle"))
        for line in (
            "· 日常从桌面快捷方式或开始菜单「Cathay 系列」里的「CathayHub 统一入口」进入；",
            "· 首次使用会引导你确认书库目录并建立文件名索引；",
            "· 原有索引库与个人设置保持不变；更多说明见安装目录里的《使用指南.md》。",
        ):
            fl2.addWidget(_label(line, "CardBody", wrap=True))
        lay.addLayout(holder2)
        lay.addStretch(1)

    def initializePage(self):
        res = self.wizard().progress_page.result
        opts = self.wizard().options_page.options()
        self._launch = bool(opts.get("opt_launch"))
        if res:
            self._target = res.target
            self.lbl_target.setText(f"安装位置：{res.target}")
            extra = []
            if res.relocated_from:
                extra.append(f"已从旧位置迁移个人数据并清理旧目录：{res.relocated_from}")
            if res.preserved:
                extra.append(f"已保留 {len(res.preserved)} 项原有个人数据 / 配置。")
            extra.append(f"共安装 {res.file_count} 个文件（{res.total_bytes / 1048576:.0f} MB）。")
            self.lbl_extra.setText("\n".join(extra))
        if not self._launch:
            self.sub.setText(f"版本 {C.VERSION} 已就绪。")

    def validatePage(self) -> bool:
        if self._launch and self._target:
            exe = os.path.join(self._target, C.LAUNCHER_EXE)
            if os.path.isfile(exe):
                QProcess.startDetached(exe, [], self._target)
        return True


class Wizard(QWizard):
    def __init__(self, ctx: SetupContext, default_root: str | None = None):
        super().__init__()
        self.ctx = ctx
        self._closing = False
        self.setWindowTitle(f"CathayHub {C.VERSION} 安装程序")
        self.setWizardStyle(QWizard.WizardStyle.ClassicStyle)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)
        self.setOption(QWizard.WizardOption.HaveHelpButton, False)
        self.setButtonText(QWizard.WizardButton.NextButton, "下一步 >")
        self.setButtonText(QWizard.WizardButton.BackButton, "< 上一步")
        self.setButtonText(QWizard.WizardButton.CancelButton, "取消")
        self.setButtonText(QWizard.WizardButton.FinishButton, "完成")
        self.resize(1000, 680)
        self.setMinimumSize(920, 620)

        self.welcome_page = WelcomePage(ctx)
        self.path_page = PathPage(ctx)
        self.options_page = OptionsPage(ctx)
        self.progress_page = ProgressPage(ctx)
        self.finish_page = FinishPage(ctx)
        self.setPage(0, self.welcome_page)
        self.setPage(1, self.path_page)
        self.setPage(2, self.options_page)
        self.setPage(3, self.progress_page)
        self.setPage(4, self.finish_page)
        self.setStartId(0)
        self.currentIdChanged.connect(self._sync_buttons)
        self._update_watermark()
        self._sync_buttons(0)

    # 左侧水印随窗口高度重画
    def _update_watermark(self):
        self.setPixmap(QWizard.WizardPixmap.WatermarkPixmap, theme.make_watermark(self.height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_watermark()

    def _sync_buttons(self, _page_id: int):
        for kind in (QWizard.WizardButton.NextButton, QWizard.WizardButton.FinishButton):
            b = self.button(kind)
            if b:
                b.setObjectName("Primary")
                b.style().unpolish(b)
                b.style().polish(b)

    def close_after_failure(self):
        """回滚完成后直接关闭向导，不再弹"确定取消吗"。"""
        self._closing = True
        self.reject()

    def reject(self):
        pp = self.progress_page
        if not self._closing and pp.worker and pp.worker.isRunning() and not pp._finished:
            r = QMessageBox.question(
                self, C.APP_TITLE,
                "安装正在进行中，确定要取消吗？\n\n"
                "取消后本次已释放的文件会被自动清理，不会留下半成品，已安装的旧版本不受影响。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if r != QMessageBox.StandardButton.Yes:
                return
            self._closing = False
            pp.cancel_install()
            return
        # 等待线程收尾，避免退出时 QThread 仍在运行
        if pp.worker and pp.worker.isRunning():
            pp.worker.cancel()
            pp.worker.wait(8000)
        super().reject()
