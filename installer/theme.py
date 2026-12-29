# -*- coding: utf-8 -*-
"""安装向导的视觉样式：青墨绿 + 暖金，左侧水墨式水印栏。

所有装饰都用 QPainter 现画，不依赖外部图片资源。
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPixmap, QPolygonF)

from . import constants as C

ACCENT = "#0F6169"
DARK = "#0A4149"
LIGHT = "#2E8F94"
GOLD = "#C9A227"
GOLD_LIGHT = "#E3C766"
CREAM = "#FBF6E6"
BG = "#F4F8F8"
TEXT = "#17252A"
MUTED = "#5E7175"
BORDER = "#D5E2E2"


def qss() -> str:
    return f"""
QWizard {{ background: {BG}; }}
QWizardPage {{ background: {BG}; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#Title {{ font-size: 24px; font-weight: 700; color: {DARK}; }}
QLabel#Subtitle {{ font-size: 13px; color: {MUTED}; }}
QLabel#CardTitle {{ font-size: 14px; font-weight: 700; color: {DARK}; }}
QLabel#CardBody {{ font-size: 12px; color: {TEXT}; }}
QLabel#Muted {{ font-size: 12px; color: {MUTED}; }}
QLabel#WarnCard {{ font-size: 13px; color: #5A470F; }}
QFrame#Card {{
    background: #FFFFFF;
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#UpgradeCard {{
    background: {CREAM};
    border: 1px solid {GOLD_LIGHT};
    border-radius: 10px;
}}
QFrame#Rule {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: none; }}
QLineEdit {{
    background: #FFFFFF;
    border: 1px solid #B9CCCC;
    border-radius: 6px;
    padding: 7px 10px;
    font-size: 13px;
    color: {TEXT};
}}
QLineEdit:focus {{ border: 1px solid {LIGHT}; }}
QPushButton {{
    background: #FFFFFF;
    border: 1px solid #B9CCCC;
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 13px;
    color: {TEXT};
}}
QPushButton:hover {{ border-color: {LIGHT}; background: #F2FBFB; }}
QPushButton:disabled {{ color: #9AA9A9; background: #EDF2F2; border-color: #D5DFDF; }}
QPushButton#Primary {{
    background: {ACCENT};
    color: #FFFFFF;
    border: 1px solid {DARK};
    border-radius: 6px;
    padding: 7px 22px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {LIGHT}; }}
QPushButton#Primary:disabled {{ background: #9DB9B8; border-color: #9DB9B8; color: #F0F5F5; }}
QCheckBox {{ font-size: 13px; color: {TEXT}; spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
QProgressBar {{
    border: 1px solid {BORDER};
    border-radius: 6px;
    background: #FFFFFF;
    height: 18px;
    text-align: center;
    font-size: 11px;
    color: {DARK};
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QPlainTextEdit {{
    background: #FFFFFF;
    border: 1px solid {BORDER};
    border-radius: 6px;
    font-size: 12px;
    color: #2A3A3D;
}}
QMessageBox {{ background: {BG}; }}
"""


def _font(px: int, bold: bool = False) -> QFont:
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(px)
    if bold:
        f.setWeight(QFont.Weight.Bold)
    return f


def make_watermark(height: int) -> QPixmap:
    """画左侧竖幅：青墨绿渐变 + 斜织纹 + 金色内框 + 书脊装饰 + 标题。"""
    h = max(420, int(height))
    w = 250
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    # 底色渐变
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0.0, QColor("#0E5B63"))
    g.setColorAt(0.55, QColor("#0B4A52"))
    g.setColorAt(1.0, QColor("#083840"))
    p.fillRect(0, 0, w, h, QBrush(g))

    # 斜织纹
    p.setPen(QPen(QColor(255, 255, 255, 10), 1))
    for x in range(-h, w + h, 18):
        p.drawLine(x, 0, x + h, h)
    for y in range(0, h, 26):
        p.setPen(QPen(QColor(255, 255, 255, 8), 1))
        p.drawLine(0, y, w, y - 40)

    # 金色内框
    p.setPen(QPen(QColor(GOLD), 1.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(16, 16, w - 32, h - 32)
    p.setPen(QPen(QColor(201, 162, 39, 110), 1))
    p.drawRect(22, 22, w - 44, h - 44)

    # 四角小菱形
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(GOLD_LIGHT))
    for cx, cy in ((16, 16), (w - 16, 16), (16, h - 16), (w - 16, h - 16)):
        p.drawPolygon(QPolygonF([QPointF(cx, cy - 5), QPointF(cx + 5, cy),
                                 QPointF(cx, cy + 5), QPointF(cx - 5, cy)]))

    # 书脊竖条（仿线装书书脊）
    p.setBrush(QColor(255, 255, 255, 18))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(42, 86, 10, h - 172), 5, 5)
    p.drawRoundedRect(QRectF(w - 52, 86, 10, h - 172), 5, 5)

    # 标题
    p.setPen(QColor("#F5EFD8"))
    p.setFont(_font(34, True))
    p.drawText(QRectF(58, 108, w - 100, 120), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, "Cathay\nHub")
    p.setPen(QColor(GOLD_LIGHT))
    p.setFont(_font(15, True))
    p.drawText(QRectF(60, 242, w - 100, 30), Qt.AlignmentFlag.AlignLeft, "安装向导")
    p.setPen(QPen(QColor(201, 162, 39, 180), 1.2))
    p.drawLine(60, 282, w - 62, 282)

    p.setPen(QColor(235, 245, 244, 215))
    p.setFont(_font(12))
    p.drawText(QRectF(60, 300, w - 100, 90), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
               f"版本 {C.VERSION}\n学术书库 · 检索 · 阅读")

    # 底部小字
    p.setPen(QColor(235, 245, 244, 150))
    p.setFont(_font(11))
    p.drawText(QRectF(58, h - 86, w - 100, 50),
               Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
               "Cathay 系列\n面向人文社科研究者")
    p.end()
    return pm


def card(object_name: str = "Card") -> "QFrame":
    from PyQt6.QtWidgets import QFrame
    f = QFrame()
    f.setObjectName(object_name)
    return f
