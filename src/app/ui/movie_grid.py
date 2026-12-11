"""海报网格：异步加载封面 + 自绘 delegate，避免阻塞 UI 线程。

设计要点：
- PosterLoader 用 QNetworkAccessManager 异步下载，按影片 id 做内存 LRU 缓存，
  重复滚动不重复请求；下载失败只发 error 信号，不抛异常。
- MovieDelegate 自绘海报、片名、评分，缺失字段画占位块，不留空白。
- MovieGrid 只负责展示与选择，数据由外部（main_window）灌入，不自己发请求。
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Dict, List, Optional

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QObject, QPoint,
                            QRect, QSize, Qt, QUrl, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QPainter,
                           QPen, QPixmap)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QAbstractItemView, QLabel, QListView,
                               QPushButton, QStackedWidget, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from .. import douban, net
from ..models import MovieBrief

# ---------------------------------------------------------------- 常量

CARD_W = 150          # 单卡宽度
POSTER_H = 210        # 海报高度
TITLE_H = 40          # 片名区高度
RATE_H = 22           # 评分条高度
CARD_H = POSTER_H + TITLE_H + RATE_H + 18   # 18 = 上边距6 + 海报后间距6 + 下边距6
LRU_LIMIT = 200       # 内存中保留的海报张数

COLOR_PLACEHOLDER = QColor("#2b2f36")
COLOR_TEXT = QColor("#e8eaed")
COLOR_SUB = QColor("#9aa0a6")
COLOR_RATE = QColor("#f5b301")


# ---------------------------------------------------------------- 海报异步加载

class PosterLoader(QObject):
    """异步下载海报，成功后发 ready(key, pixmap)。"""

    ready = Signal(str, QPixmap)
    failed = Signal(str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._nam = QNetworkAccessManager(self)
        self._nam.setTransferTimeout(10000)
        self._cache: "OrderedDict[str, QPixmap]" = OrderedDict()
        self._pending: Dict[str, QNetworkReply] = {}
        self._finished = self._nam.finished.connect(self._on_finished)

    def pixmap(self, key: str) -> Optional[QPixmap]:
        """命中缓存则返回，并把该项移到 LRU 尾部。"""
        pm = self._cache.get(key)
        if pm is not None:
            self._cache.move_to_end(key)
        return pm

    def load(self, key: str, url: str) -> None:
        """请求海报。key 为空或 url 为空时直接失败，不发起请求。"""
        if not key or not url:
            self.failed.emit(key)
            return
        cached = self.pixmap(key)
        if cached is not None:
            self.ready.emit(key, cached)
            return
        if key in self._pending:
            return                      # 已在下载中，去重
        req = QNetworkRequest(QUrl(url))
        req.setUrl(url)
        req.setRawHeader(b"Referer", b"https://movie.douban.com/")
        req.setRawHeader(b"User-Agent", net.UA.encode("utf-8"))
        reply = self._nam.get(req)
        self._pending[key] = reply
        reply.finished.connect(lambda k=key: self._on_reply(k))

    def _on_reply(self, key: str) -> None:
        reply = self._pending.pop(key, None)
        if reply is None:
            return
        if reply.error() != QNetworkReply.NoError:
            self.failed.emit(key)
            return
        pm = QPixmap()
        if not pm.loadFromData(reply.readAll()):
            self.failed.emit(key)
            return
        self._cache[key] = pm
        self._cache.move_to_end(key)
        while len(self._cache) > LRU_LIMIT:
            self._cache.popitem(last=False)
        self.ready.emit(key, pm)

    def _on_finished(self, reply: QNetworkReply) -> None:
        reply.deleteLater()

    def clear(self) -> None:
        self._cache.clear()


# ---------------------------------------------------------------- 数据模型

class MovieListModel(QAbstractListModel):
    """承载 MovieBrief 列表，供 QListView 消费。"""

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._items: List[MovieBrief] = []

    def set_items(self, items: List[MovieBrief]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def item_at(self, row: int) -> Optional[MovieBrief]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent=QModelIndex()) -> int:      # noqa: N802
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        it = self.item_at(index.row())
        if it is None:
            return None
        if role == Qt.DisplayRole:
            return it.title
        if role == Qt.UserRole:
            return it
        return None


# ---------------------------------------------------------------- 自绘卡片

class MovieDelegate(QStyledItemDelegate):
    """绘制单张海报卡：海报 + 片名 + 评分。"""

    def __init__(self, loader: PosterLoader, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._loader = loader

    def sizeHint(self, option, index):
        return QSize(CARD_W, CARD_H)

    def paint(self, painter: QPainter, option, index):
        it = index.data(Qt.UserRole)
        if it is None:
            return super().paint(painter, option, index)

        painter.save()
        rect = option.rect
        # 选中态背景
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(QPen(QColor("#4a90d9"), 2))
            painter.setBrush(QColor("#2a3a4d"))
            painter.drawRoundedRect(rect.adjusted(1, 1, -2, -2), 6, 6)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        poster_rect = QRect(rect.left() + 6, rect.top() + 6,
                            rect.width() - 12, POSTER_H)
        pm = self._loader.pixmap(it.id)
        if pm is not None and not pm.isNull():
            painter.setClipRect(poster_rect)
            scaled = pm.scaled(poster_rect.size(), Qt.KeepAspectRatioByExpanding,
                               Qt.SmoothTransformation)
            dx = max(0, (scaled.width() - poster_rect.width()) // 2)
            dy = max(0, (scaled.height() - poster_rect.height()) // 2)
            painter.drawPixmap(poster_rect.topLeft() - QPoint(dx, dy), scaled)
            painter.setClipping(False)
        else:
            painter.setBrush(COLOR_PLACEHOLDER)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(poster_rect, 4, 4)
            fm = QFontMetrics(option.font)
            painter.setPen(COLOR_SUB)
            painter.drawText(poster_rect, Qt.AlignCenter,
                             fm.elidedText(it.title or "暂无海报", Qt.ElideMiddle,
                                           poster_rect.width() - 12))

        # 片名
        y = poster_rect.bottom() + 6
        title_rect = QRect(rect.left() + 6, y, rect.width() - 12, TITLE_H)
        fm = QFontMetrics(option.font)
        painter.setPen(COLOR_TEXT)
        painter.drawText(title_rect, Qt.AlignTop | Qt.AlignHCenter | Qt.TextWordWrap,
                         fm.elidedText(it.title or "未知片名", Qt.ElideRight,
                                       title_rect.width() * 2))

        # 评分
        rate_rect = QRect(rect.left() + 6, title_rect.bottom(),
                          rect.width() - 12, RATE_H)
        painter.setPen(COLOR_RATE if it.rate else COLOR_SUB)
        rate_text = f"★ {it.rate}" if it.rate else "暂无评分"
        painter.drawText(rate_rect, Qt.AlignCenter,
                         fm.elidedText(rate_text, Qt.ElideRight, rate_rect.width()))
        painter.restore()


# ---------------------------------------------------------------- 网格控件

class MovieGrid(QWidget):
    """三栏共用的海报网格：正常态 / 空态 / 错误态（带重试）。"""

    picked = Signal(object)          # MovieBrief
    retryRequested = Signal()        # 请求外部重新拉取当前栏数据

    def __init__(self, loader: PosterLoader, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._loader = loader
        self._model = MovieListModel(self)
        self._current: List[MovieBrief] = []

        self._view = QListView()
        self._view.setModel(self._model)
        self._view.setViewMode(QListView.IconMode)
        self._view.setResizeMode(QListView.Adjust)
        self._view.setUniformItemSizes(True)
        self._view.setGridSize(QSize(CARD_W, CARD_H))
        self._view.setSpacing(8)
        self._view.setWordWrap(False)
        self._view.setSelectionMode(QAbstractItemView.SingleSelection)
        self._view.setSelectionRectVisible(False)
        self._view.setDragEnabled(False)
        self._view.setMouseTracking(True)
        self._view.setItemDelegate(MovieDelegate(loader, self))
        self._view.clicked.connect(self._on_clicked)
        # 海报异步到位后重绘可见区域；delegate 是 QObject，不能直接 update()
        self._loader.ready.connect(lambda *_: self._view.viewport().update())
        self._loader.failed.connect(lambda *_: self._view.viewport().update())

        self._btn_retry = QPushButton("重新加载")
        self._btn_retry.clicked.connect(self._on_retry)
        self._btn_retry.setFixedWidth(120)

        self._lbl_msg = QLabel()
        self._lbl_msg.setAlignment(Qt.AlignCenter)
        self._lbl_msg.setWordWrap(True)

        err = QWidget()
        lay = QVBoxLayout(err)
        lay.addStretch(1)
        lay.addWidget(self._lbl_msg)
        lay.addWidget(self._btn_retry, 0, Qt.AlignHCenter)
        lay.addStretch(1)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._view)      # 0 正常
        self._stack.addWidget(err)             # 1 空/错误

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._stack)

    # -- 对外
    def set_movies(self, items: List[MovieBrief], error: str = "") -> None:
        """灌入数据。error 非空时显示错误态并保留重试按钮。"""
        self._current = list(items)
        self._model.set_items(self._current)
        if error:
            self.show_message(error, retry=True)
        elif not self._current:
            self.show_message("暂无影片数据", retry=True)
        else:
            self._stack.setCurrentIndex(0)
            # 预热可见区域海报，减少滚动白块
            for it in self._current[:40]:
                if self._loader.pixmap(it.id) is None:
                    self._loader.load(it.id, it.cover)

    def show_message(self, text: str, retry: bool = False) -> None:
        """在网格区域展示提示文案；retry 决定是否显示重试按钮。"""
        self._lbl_msg.setText(text)
        self._btn_retry.setVisible(retry)
        self._stack.setCurrentIndex(1)

    def show_loading(self, text: str = "正在加载…") -> None:
        self.show_message(text, retry=False)

    def select_first(self) -> None:
        if self._model.rowCount():
            self._view.setCurrentIndex(self._model.index(0, 0))

    def current_item(self) -> Optional[MovieBrief]:
        idx = self._view.currentIndex()
        return self._model.item_at(idx.row()) if idx.isValid() else None

    # -- 内部
    def _on_clicked(self, index: QModelIndex) -> None:
        it = self._model.item_at(index.row())
        if it is not None:
            self.picked.emit(it)

    def _on_retry(self) -> None:
        self.retryRequested.emit()

