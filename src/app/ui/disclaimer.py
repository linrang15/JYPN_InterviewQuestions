"""第三方购票免责声明。

首次点击「选座购票」时弹出，勾选「总是允许」后写入 QSettings，
之后不再打扰；用户可在设置里重置该选项。
"""
from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
)

# QSettings 键名，集中定义避免各处硬编码字符串
SETTING_ALWAYS_ALLOW = "ticket/always_allow"
SETTING_DISCLAIMER_VERSION = "ticket/disclaimer_version"
DISCLAIMER_VERSION = "1"

TITLE = "第三方购票服务免责声明"

BODY = (
    "您即将离开本工具，前往第三方平台（猫眼电影）完成选座购票。\n\n"
    "1) 本工具仅提供影片信息展示，不提供任何购票服务，也不从中获利。\n"
    "2) 购票流程、票价、退改规则与售后服务均由第三方平台负责，"
    "本工具无法干预，也无法代为处理纠纷。\n"
    "3) 第三方平台的影院城市由其按您的网络 IP 定位，"
    "可能与本工具中选择的「{city}」不一致，请在下单前自行确认影院与场次城市。\n"
    "4) 影片数据版权归豆瓣电影及片方所有，本工具不存储、不分发任何影视内容。\n"
    "5) 本工具仅用于技术评估与个人学习，请勿用于商业用途。"
)


def _settings() -> QSettings:
    return QSettings("DoubanTools", "DoubanMovie")


def is_disclaimer_passed() -> bool:
    """是否已同意过当前版本的免责声明。"""
    s = _settings()
    if s.value(SETTING_DISCLAIMER_VERSION) != DISCLAIMER_VERSION:
        return False
    return bool(s.value(SETTING_ALWAYS_ALLOW, False))


def reset_disclaimer() -> None:
    """重置同意状态（设置页「恢复免责声明提示」调用）。"""
    s = _settings()
    s.setValue(SETTING_ALWAYS_ALLOW, False)
    s.setValue(SETTING_DISCLAIMER_VERSION, "")


class DisclaimerDialog(QDialog):
    """免责声明对话框：同意 / 取消，可勾选记住选择。"""

    def __init__(self, city_name: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setMinimumWidth(460)

        body = QLabel(BODY.format(city=city_name or "所选城市"))
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self._remember = QCheckBox("总是允许跳转，不再提示")
        self._remember.setChecked(False)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.Ok).setText("同意并继续")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(body)
        layout.addWidget(self._remember)
        layout.addWidget(buttons)

    def remember(self) -> bool:
        return self._remember.isChecked()


def ensure_ticket_consent(city_name: str = "", parent=None) -> bool:
    """购票前的统一闸门：返回 True 表示允许跳转。

    已同意过则直接放行，不弹窗；否则弹出对话框由用户决定。
    """
    if is_disclaimer_passed():
        return True

    dlg = DisclaimerDialog(city_name, parent)
    if dlg.exec() != QDialog.Accepted:
        return False

    if dlg.remember():
        s = _settings()
        s.setValue(SETTING_ALWAYS_ALLOW, True)
        s.setValue(SETTING_DISCLAIMER_VERSION, DISCLAIMER_VERSION)
    return True
