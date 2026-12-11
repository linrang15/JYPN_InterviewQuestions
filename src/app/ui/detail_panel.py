"""右侧详情面板：展示单部影片详情 + 选座购票入口。

设计要点：
- 面板只负责展示，取数由 main_window 经 worker 派发，本模块不发请求。
- 海报复用 movie_grid.PosterLoader（异步 + LRU），与网格共享缓存，
  双击已浏览过的影片时海报可秒出。
- 正常态 / 加载态 / 错误态用 QStackedWidget 切换，接口失败只换文案，不崩溃。
- 「选座购票」走 models.MovieBrief.ticket_url，用系统浏览器打开，
  不在应用内嵌网页（豆瓣购票页需登录，内嵌体验差）。
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from ..models import MovieBrief, MovieDetail
from .glow_button import GlowButton
from .movie_grid import PosterLoader

POSTER_W = 180
POSTER_H = 252


class DetailPanel(QWidget):
    """影片详情面板。"""

    ticketRequested = Signal(object)      # MovieBrief，便于外部埋点/拦截

    def __init__(self, loader: PosterLoader, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._loader = loader
        self._current: Optional[MovieBrief] = None
        self._poster_key = ""

        # -- 正常态控件
        self._lbl_poster = QLabel("暂无海报")
        self._lbl_poster.setFixedSize(POSTER_W, POSTER_H)
        self._lbl_poster.setAlignment(Qt.AlignCenter)
        self._lbl_poster.setObjectName("detailPoster")

        self._lbl_title = QLabel()
        self._lbl_title.setWordWrap(True)
        f = self._lbl_title.font()
        f.setPointSize(f.pointSize() + 4)
        f.setBold(True)
        self._lbl_title.setFont(f)

        self._lbl_meta = QLabel()
        self._lbl_meta.setWordWrap(True)
        self._lbl_meta.setObjectName("detailSub")

        self._lbl_rate = QLabel()
        self._lbl_rate.setObjectName("detailRate")

        self._lbl_credits = QLabel()
        self._lbl_credits.setWordWrap(True)
        self._lbl_credits.setTextInteractionFlags(Qt.TextBrowserInteraction)

        self._txt_intro = QLabel()
        self._txt_intro.setWordWrap(True)
        self._txt_intro.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._txt_intro.setObjectName("introText")
        self._txt_intro.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)

        intro_area = QScrollArea()
        intro_area.setObjectName("introScroll")
        intro_area.setWidgetResizable(True)
        intro_area.setWidget(self._txt_intro)
        intro_area.setMinimumHeight(120)

        self._btn_ticket = GlowButton("选座购票")
        self._btn_ticket.setObjectName("primaryButton")
        self._btn_ticket.setFixedWidth(160)
        self._btn_ticket.setFixedHeight(38)
        self._btn_ticket.clicked.connect(self._on_ticket)

        info = QVBoxLayout()
        info.setSpacing(6)
        info.addWidget(self._lbl_title)
        info.addWidget(self._lbl_rate)
        info.addWidget(self._lbl_meta)
        info.addWidget(self._lbl_credits)
        info.addStretch(1)

        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self._lbl_poster, 0, Qt.AlignTop)
        top.addLayout(info, 1)

        section = QLabel("剧情简介")
        section.setObjectName("sectionTitle")

        ticket_row = QHBoxLayout()
        ticket_row.addWidget(self._btn_ticket, 0, Qt.AlignLeft)
        ticket_row.addStretch(1)

        body = QVBoxLayout()
        body.setContentsMargins(16, 16, 16, 16)
        body.setSpacing(10)
        body.addLayout(top)
        body.addWidget(section)
        body.addWidget(intro_area, 1)
        body.addLayout(ticket_row)

        content = QWidget()
        content.setLayout(body)

        # -- 占位态 / 错误态
        self._lbl_hint = QLabel("点击左侧影片查看详情")
        self._lbl_hint.setAlignment(Qt.AlignCenter)
        self._lbl_hint.setWordWrap(True)
        self._lbl_hint.setObjectName("detailSub")

        self._lbl_error = QLabel()
        self._lbl_error.setAlignment(Qt.AlignCenter)
        self._lbl_error.setWordWrap(True)
        self._lbl_error.setObjectName("detailSub")

        self._stack = QStackedWidget()
        self._stack.addWidget(self._lbl_hint)     # 0 占位
        self._stack.addWidget(content)            # 1 正常
        self._stack.addWidget(self._lbl_error)    # 2 错误

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._stack)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # 海报到位后刷新（key 匹配才更新，避免串图）
        self._loader.ready.connect(self._on_poster_ready)

    # -- 对外接口
    def show_placeholder(self, text: str = "点击左侧影片查看详情") -> None:
        self._current = None
        self._lbl_hint.setText(text)
        self._stack.setCurrentIndex(0)

    def show_loading(self, brief: MovieBrief) -> None:
        """先出标题占位，海报异步补，保证 1 秒内有反馈。"""
        self._current = brief
        self._lbl_title.setText(brief.title or "加载中…")
        self._lbl_rate.setText("")
        self._lbl_meta.setText("正在获取详情…")
        self._lbl_credits.setText("")
        self._txt_intro.setText("")
        self._btn_ticket.setEnabled(False)
        self._set_poster(brief)
        self._stack.setCurrentIndex(1)

    def show_detail(self, detail: MovieDetail) -> None:
        """灌入详情。字段缺失一律留空，不抛错。"""
        brief = detail.brief
        self._current = brief
        self._set_poster(brief)

        self._lbl_title.setText(detail.headline or brief.title or "未知片名")
        rate = detail.rating_value or brief.rate
        if rate:
            count = f"  {detail.rating_count} 人评价" if detail.rating_count else ""
            self._lbl_rate.setText(f"★ {rate}{count}")
        else:
            self._lbl_rate.setText("暂无评分")
        self._lbl_meta.setText(detail.meta_line or "暂无更多信息")
        self._lbl_credits.setText(detail.credits)
        self._txt_intro.setText(detail.intro or "暂无剧情简介")
        self._btn_ticket.setEnabled(bool(brief.id))
        self._stack.setCurrentIndex(1)

    def show_error(self, message: str) -> None:
        """接口失败：显示错误文案，保留占位态可再次选择。"""
        self._lbl_error.setText(f"详情加载失败\n\n{message}")
        self._stack.setCurrentIndex(2)

    def current_brief(self) -> Optional[MovieBrief]:
        return self._current

    # -- 内部
    def _set_poster(self, brief: MovieBrief) -> None:
        key = brief.id or ""
        self._poster_key = key
        pm = self._loader.pixmap(key)
        if pm is not None and not pm.isNull():
            self._paint_poster(pm)
        else:
            self._lbl_poster.setText("海报加载中…")
            self._loader.load(key, brief.cover)

    def _paint_poster(self, pm: QPixmap) -> None:
        scaled = pm.scaled(self._lbl_poster.size(), Qt.KeepAspectRatio,
                           Qt.SmoothTransformation)
        self._lbl_poster.setPixmap(scaled)

    def _on_poster_ready(self, key: str, pm: QPixmap) -> None:
        if key and key == self._poster_key:
            self._paint_poster(pm)

    def _on_ticket(self) -> None:
        """只发信号，不自行打开链接。

        免责声明闸门由 main_window 统一处理，避免存在第二条绕过弹窗的路径。
        """
        brief = self._current
        if brief is None or not brief.id:
            return
        self.ticketRequested.emit(brief)
