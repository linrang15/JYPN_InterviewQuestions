"""带流动环绕光线的按钮，用于「选座购票」等需要强调的入口。

光线用旋转的圆锥渐变描边实现，颜色取自当前主题，深/浅色下都可见。
"""
from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPen
from PySide6.QtWidgets import QPushButton

from . import theme


class GlowButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._angle = 0.0
        self._anim = QPropertyAnimation(self, b"angle", self)
        self._anim.setDuration(2600)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(360.0)
        self._anim.setLoopCount(-1)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)

    def _get_angle(self) -> float:
        return self._angle

    def _set_angle(self, value: float) -> None:
        self._angle = float(value)
        self.update()

    angle = Property(float, _get_angle, _set_angle)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._anim.start()

    def hideEvent(self, event) -> None:
        self._anim.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isEnabled():
            return
        c = theme.colors()
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        halo = QColor(c["glowHalo"])
        for offset, alpha in ((-2, 22), (-1, 40)):
            col = QColor(halo)
            col.setAlpha(alpha)
            painter.setPen(QPen(col, 1.4))
            painter.drawRoundedRect(rect.adjusted(offset, offset, -offset, -offset), 9, 9)

        core = QColor(c["glowCore"])
        fade = QColor(core)
        fade.setAlpha(0)
        grad = QConicalGradient(rect.center(), self._angle)
        grad.setColorAt(0.0, fade)
        grad.setColorAt(0.12, core)
        grad.setColorAt(0.30, fade)
        grad.setColorAt(1.0, fade)
        painter.setPen(QPen(QBrush(grad), 2.2))
        painter.drawRoundedRect(rect, 8, 8)
        painter.end()
