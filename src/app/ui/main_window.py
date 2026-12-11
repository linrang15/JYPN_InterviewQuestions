"""主窗口：顶部城市/搜索，左侧三栏导航，中间海报网格，右侧详情。

数据流约定：
- 所有网络调用都经 FetchWorker 派发，UI 线程只负责渲染；
- 每个视图用 generation 计数丢弃过期响应（切城市、切栏、连续搜索）；
- 视图数据在内存中留一份，切回时先展示旧数据，再按需刷新；
- 网络层已做缓存兜底，这里只负责把「离线缓存」状态提示给用户。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QCompleter, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)
from pypinyin import lazy_pinyin

from .. import net
from ..models import City, MovieBrief
from . import disclaimer, theme
from .detail_panel import DetailPanel
from .movie_grid import MovieGrid, PosterLoader
from .worker import FetchWorker, Task, briefs_of, cities_of

VIEW_NOWPLAYING = "nowplaying"
VIEW_RANK = "rank"
VIEW_SEARCH = "search"

NAV_LABELS = {
    VIEW_NOWPLAYING: "正在热映",
    VIEW_RANK: "高分评选",
    VIEW_SEARCH: "搜索结果",
}
RANK_TAGS = ("热门", "华语", "欧美")
FALLBACK_CITY = City(uid="beijing", name="北京")


def _settings() -> QSettings:
    return QSettings("DoubanTools", "DoubanMovie")


def _rate_value(movie: MovieBrief) -> float:
    try:
        return float(movie.rate)
    except (TypeError, ValueError):
        return -1.0


def _city_letter(name: str) -> str:
    """城市拼音首字母（A-Z），非字母归入 # 组。"""
    py = lazy_pinyin(name)
    first = (py[0][:1] if py else name[:1]).upper()
    return first if first.isascii() and first.isalpha() else "#"


def _city_sort_key(city: City):
    py = "".join(lazy_pinyin(city.name))
    letter = _city_letter(city.name)
    return (letter == "#", letter, py, city.name)


class MainWindow(QMainWindow):
    """应用主窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("豆瓣热映 · 桌面版")
        self.resize(1320, 840)
        self.setMinimumSize(1080, 700)

        self._loader = PosterLoader(self)
        self._workers: Dict[int, FetchWorker] = {}
        self._cities: List[City] = []
        self._city: Optional[City] = None
        self._city_ids: set[str] = set()
        self._view = VIEW_NOWPLAYING
        self._view_data: Dict[str, List[MovieBrief]] = {}
        self._gen = {VIEW_NOWPLAYING: 0, VIEW_RANK: 0, VIEW_SEARCH: 0}
        self._detail_gen = 0
        self._last_search = ""

        self._build_actions()
        self._build_ui()
        self._restore_geometry()
        self._load_cities()

    # ---------------------------------------------------------------- UI 搭建

    def _build_actions(self) -> None:
        self._act_theme = QAction("", self)
        self._act_theme.setShortcut(QKeySequence("Ctrl+T"))
        self._act_theme.triggered.connect(self._toggle_theme)
        self._update_theme_action()

        self._act_refresh = QAction("刷新当前列表", self)
        self._act_refresh.setShortcut(QKeySequence(QKeySequence.StandardKey.Refresh))
        self._act_refresh.triggered.connect(self._reload_current)

        self._act_clear_cache = QAction("清理本地缓存…", self)
        self._act_clear_cache.triggered.connect(self._clear_cache)

        self._act_reset_disclaimer = QAction("重置购票免责声明…", self)
        self._act_reset_disclaimer.triggered.connect(self._reset_disclaimer)

        quit_act = QAction("退出", self)
        quit_act.setShortcut(QKeySequence(QKeySequence.StandardKey.Quit))
        quit_act.triggered.connect(self.close)

        tool_menu = self.menuBar().addMenu("工具")
        tool_menu.addAction(self._act_theme)
        tool_menu.addSeparator()
        tool_menu.addAction(self._act_refresh)
        tool_menu.addSeparator()
        tool_menu.addAction(self._act_clear_cache)
        tool_menu.addAction(self._act_reset_disclaimer)
        tool_menu.addSeparator()
        tool_menu.addAction(quit_act)

    def _build_ui(self) -> None:
        title = QLabel("豆瓣热映")
        title.setObjectName("appTitle")
        sub = QLabel("数据来自豆瓣电影，仅供技术评估与个人学习")
        sub.setObjectName("appSub")

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(title)
        title_box.addWidget(sub)

        self._city_combo = QComboBox()
        self._city_combo.setEditable(True)
        self._city_combo.setInsertPolicy(QComboBox.NoInsert)
        self._city_combo.setMinimumWidth(180)
        self._city_combo.setMaxVisibleItems(16)
        self._city_combo.lineEdit().setPlaceholderText("输入城市名过滤")
        self._city_combo.activated.connect(self._on_city_activated)
        self._city_combo.lineEdit().returnPressed.connect(self._commit_city_text)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("搜索影片，回车检索当前城市")
        self._search_edit.setMinimumWidth(260)
        self._search_edit.returnPressed.connect(self._on_search)

        btn_search = QPushButton("搜索")
        btn_search.clicked.connect(self._on_search)

        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._reload_current)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addLayout(title_box)
        header.addStretch(1)
        header.addWidget(QLabel("城市"))
        header.addWidget(self._city_combo)
        header.addWidget(self._search_edit)
        header.addWidget(btn_search)
        header.addWidget(btn_refresh)

        # -- 左侧导航
        nav = QFrame()
        nav.setObjectName("panel")
        nav.setFixedWidth(172)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(12, 14, 12, 14)
        nav_layout.setSpacing(6)

        nav_title = QLabel("浏览")
        nav_title.setObjectName("appSub")
        nav_layout.addWidget(nav_title)

        self._nav_buttons: Dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for view, label in NAV_LABELS.items():
            btn = QPushButton(label)
            btn.setObjectName("navButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, v=view: self._set_view(v))
            group.addButton(btn)
            nav_layout.addWidget(btn)
            self._nav_buttons[view] = btn
        self._nav_buttons[VIEW_NOWPLAYING].setChecked(True)

        tag_title = QLabel("榜单分类")
        tag_title.setObjectName("appSub")
        self._tag_combo = QComboBox()
        self._tag_combo.addItems(RANK_TAGS)
        self._tag_combo.setVisible(False)
        self._tag_combo.currentTextChanged.connect(self._on_rank_tag_changed)
        nav_layout.addSpacing(6)
        nav_layout.addWidget(tag_title)
        nav_layout.addWidget(self._tag_combo)

        nav_layout.addStretch(1)
        nav_hint = QLabel("点击卡片查看详情\n切换城市会刷新当前列表")
        nav_hint.setObjectName("navHint")
        nav_hint.setWordWrap(True)
        nav_layout.addWidget(nav_hint)

        # -- 中间网格 + 右侧详情
        self._grid = MovieGrid(self._loader)
        self._grid.picked.connect(self._on_pick)
        self._grid.retryRequested.connect(self._reload_current)

        self._detail = DetailPanel(self._loader)
        self._detail.setMinimumWidth(400)
        self._detail.setMaximumWidth(480)
        self._detail.ticketRequested.connect(self._on_ticket)
        self._detail.show_placeholder()

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(nav)
        body.addWidget(self._grid, 1)
        body.addWidget(self._detail)

        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.setSpacing(12)
        outer.addLayout(header)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)

        self._lbl_cache = QLabel("离线缓存数据，可能不是最新")
        self._lbl_cache.setObjectName("cacheHint")
        self._lbl_cache.hide()
        self.statusBar().addPermanentWidget(self._lbl_cache)
        self.statusBar().showMessage("正在启动…")

    # ---------------------------------------------------------------- 生命周期

    def _restore_geometry(self) -> None:
        geo = _settings().value("ui/geometry")
        if geo:
            self.restoreGeometry(geo)

    def closeEvent(self, event) -> None:
        _settings().setValue("ui/geometry", self.saveGeometry())
        # 退出时给在途请求一点收尾时间，避免 QThread 被直接销毁
        for worker in list(self._workers.values()):
            if not worker.wait(2000):
                worker.terminate()
                worker.wait(500)
        super().closeEvent(event)

    # ---------------------------------------------------------------- 城市

    def _load_cities(self) -> None:
        self.statusBar().showMessage("正在加载城市列表…")
        self._start(Task.CITIES, (), self._on_cities_ok, self._on_cities_fail)

    def _on_cities_ok(self, payload, worker: FetchWorker, gen: int = 0) -> None:
        cities = cities_of(payload)
        if not cities:
            self._on_cities_fail("城市列表为空", worker)
            return
        self._populate_cities(cities)
        self._update_cache_hint(worker.from_cache)

    def _on_cities_fail(self, message: str, worker: Optional[FetchWorker] = None) -> None:
        self._populate_cities([FALLBACK_CITY])
        self.statusBar().showMessage(f"城市列表加载失败：{message}，已回退到北京")
        if worker is not None:
            hint = "可尝试在工具菜单清理缓存后重试"
            self._lbl_cache.setText(hint)
            self._lbl_cache.show()

    def _populate_cities(self, cities: List[City]) -> None:
        self._cities = sorted(cities, key=_city_sort_key)
        model = QStandardItemModel(self)
        accent = QColor(theme.colors()["accent"])
        current_letter = None
        for city in self._cities:
            letter = _city_letter(city.name)
            if letter != current_letter:
                current_letter = letter
                sep = QStandardItem(letter)
                sep.setFlags(Qt.ItemFlag.NoItemFlags)
                font = sep.font()
                font.setBold(True)
                sep.setFont(font)
                sep.setForeground(accent)
                sep.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                model.appendRow(sep)
            item = QStandardItem(city.name)
            item.setData(city.uid, Qt.ItemDataRole.UserRole)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            model.appendRow(item)

        self._city_combo.blockSignals(True)
        self._city_combo.setModel(model)

        completer = QCompleter([c.name for c in self._cities], self)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setMaxVisibleItems(12)
        self._city_combo.setCompleter(completer)
        self._city_combo.blockSignals(False)

        saved = str(_settings().value("ui/last_city", "beijing"))
        index = self._city_combo.findData(saved)
        if index < 0:
            index = next(
                (i for i in range(self._city_combo.count())
                 if self._city_combo.itemData(i) is not None),
                0,
            )
        self._city_combo.setCurrentIndex(index)
        self._city = City(
            uid=str(self._city_combo.itemData(index)),
            name=self._city_combo.itemText(index),
        )
        self._load_nowplaying()

    def _on_city_activated(self, index: int) -> None:
        if index < 0 or index >= self._city_combo.count():
            return
        uid = self._city_combo.itemData(index)
        if uid is None:          # 字母分组行不可选
            return
        uid = str(uid)
        name = self._city_combo.itemText(index)
        if self._city is not None and uid == self._city.uid:
            return
        self._city = City(uid=uid, name=name)
        _settings().setValue("ui/last_city", uid)
        self._view_data.clear()
        self._city_ids = set()
        self._detail.show_placeholder()
        self._set_view(VIEW_NOWPLAYING, force_reload=True)

    def _commit_city_text(self) -> None:
        text = self._city_combo.currentText().strip()
        if not text:
            return
        index = self._city_combo.findText(text, Qt.MatchExactly)
        if index >= 0 and self._city_combo.itemData(index) is None:
            index = -1
        if index < 0:
            for i in range(self._city_combo.count()):
                if self._city_combo.itemData(i) is None:
                    continue
                if text in self._city_combo.itemText(i):
                    index = i
                    break
        if index < 0:
            self.statusBar().showMessage(f"未找到城市「{text}」")
            if self._city is not None:
                self._city_combo.setCurrentText(self._city.name)
            return
        self._city_combo.setCurrentIndex(index)
        self._on_city_activated(index)

    # ---------------------------------------------------------------- 视图切换

    def _set_view(self, view: str, force_reload: bool = False) -> None:
        if view not in NAV_LABELS:
            return
        changed = view != self._view
        self._view = view
        for key, button in self._nav_buttons.items():
            button.setChecked(key == view)
        self._tag_combo.setVisible(view == VIEW_RANK)
        if changed:
            self._detail.show_placeholder()

        if view == VIEW_NOWPLAYING:
            data = self._view_data.get(VIEW_NOWPLAYING)
            if force_reload or data is None:
                self._load_nowplaying()
            else:
                self._grid.set_movies(data)
                self.statusBar().showMessage(
                    f"「{self._city.name if self._city else ''}」共 {len(data)} 部正在热映"
                )
        elif view == VIEW_RANK:
            data = self._view_data.get(VIEW_RANK)
            if force_reload or data is None:
                self._load_rank()
            else:
                self._grid.set_movies(data)
                self.statusBar().showMessage(
                    f"「{self._tag_combo.currentText()}」共 {len(data)} 部"
                )
        else:
            data = self._view_data.get(VIEW_SEARCH)
            if force_reload and self._last_search:
                self._do_search(self._last_search)
            elif data:
                self._grid.set_movies(data)
                self.statusBar().showMessage(
                    f"搜索「{self._last_search}」共 {len(data)} 条结果"
                )
            else:
                self._grid.show_message(
                    "在上方输入片名并回车，检索当前城市正在上映的影片", retry=False
                )

    def _on_rank_tag_changed(self, _tag: str) -> None:
        self._view_data.pop(VIEW_RANK, None)
        if self._view == VIEW_RANK:
            self._load_rank()
        else:
            self._set_view(VIEW_RANK)

    def _reload_current(self) -> None:
        if self._view == VIEW_NOWPLAYING:
            self._view_data.pop(VIEW_NOWPLAYING, None)
            self._load_nowplaying()
        elif self._view == VIEW_RANK:
            self._view_data.pop(VIEW_RANK, None)
            self._load_rank()
        elif self._last_search:
            self._do_search(self._last_search)
        else:
            self._set_view(VIEW_SEARCH)

    # ---------------------------------------------------------------- 正在热映

    def _load_nowplaying(self) -> None:
        city = self._city or FALLBACK_CITY
        self._gen[VIEW_NOWPLAYING] += 1
        gen = self._gen[VIEW_NOWPLAYING]
        self._grid.show_loading(f"正在加载「{city.name}」正在热映…")
        self._start(
            Task.NOWPLAYING,
            (city.uid, 0),
            lambda payload, worker, g=gen: self._on_nowplaying_ok(payload, worker, g),
            lambda message, worker, g=gen: self._on_load_fail(
                VIEW_NOWPLAYING, message, worker, g
            ),
        )

    def _on_nowplaying_ok(self, payload, worker: FetchWorker, gen: int) -> None:
        if gen != self._gen[VIEW_NOWPLAYING]:
            return
        movies = briefs_of(payload)
        self._view_data[VIEW_NOWPLAYING] = movies
        self._city_ids = {m.id for m in movies}
        if self._view == VIEW_NOWPLAYING:
            self._grid.set_movies(movies)
            self.statusBar().showMessage(
                f"「{self._city.name if self._city else ''}」共 {len(movies)} 部正在热映"
            )
        self._update_cache_hint(worker.from_cache)

    # ---------------------------------------------------------------- 高分评选

    def _load_rank(self) -> None:
        tag = self._tag_combo.currentText() or RANK_TAGS[0]
        self._gen[VIEW_RANK] += 1
        gen = self._gen[VIEW_RANK]
        self._grid.show_loading(f"正在加载「{tag}」榜单…")
        self._start(
            Task.RANK,
            (tag, 20),
            lambda payload, worker, g=gen: self._on_rank_ok(payload, worker, g),
            lambda message, worker, g=gen: self._on_load_fail(VIEW_RANK, message, worker, g),
        )

    def _on_rank_ok(self, payload, worker: FetchWorker, gen: int) -> None:
        if gen != self._gen[VIEW_RANK]:
            return
        movies = briefs_of(payload)
        movies.sort(key=_rate_value, reverse=True)
        self._view_data[VIEW_RANK] = movies
        if self._view == VIEW_RANK:
            self._grid.set_movies(movies)
            self.statusBar().showMessage(
                f"「{self._tag_combo.currentText()}」按评分排序，共 {len(movies)} 部"
            )
        self._update_cache_hint(worker.from_cache)

    # ---------------------------------------------------------------- 搜索

    def _on_search(self) -> None:
        keyword = self._search_edit.text().strip()
        if not keyword:
            self.statusBar().showMessage("请输入片名后再搜索")
            self._search_edit.setFocus()
            return
        self._last_search = keyword
        self._set_view(VIEW_SEARCH)
        self._do_search(keyword)

    def _do_search(self, keyword: str) -> None:
        self._gen[VIEW_SEARCH] += 1
        gen = self._gen[VIEW_SEARCH]
        self._view_data.pop(VIEW_SEARCH, None)
        self._grid.show_loading(f"正在搜索「{keyword}」…")
        self._start(
            Task.SEARCH,
            (keyword, 30),
            lambda payload, worker, g=gen: self._on_search_ok(keyword, payload, worker, g),
            lambda message, worker, g=gen: self._on_load_fail(
                VIEW_SEARCH, message, worker, g
            ),
        )

    def _on_search_ok(self, keyword: str, payload, worker: FetchWorker, gen: int) -> None:
        if gen != self._gen[VIEW_SEARCH]:
            return
        raw = briefs_of(payload)
        # 命中本城热映时复用热映列表对象，保证海报/评分/上映日与热映栏完全一致
        now_by_id = {m.id: m for m in self._view_data.get(VIEW_NOWPLAYING, [])}
        filtered = [now_by_id[m.id] for m in raw if m.id in now_by_id]

        if filtered:
            movies = filtered
            note = f"当前城市匹配 {len(filtered)} 部"
        elif raw and self._city_ids:
            movies = raw
            note = "当前城市暂无匹配，以下为全站搜索结果"
        elif raw:
            movies = raw
            note = "城市热映数据尚未就绪，以下为全站搜索结果"
        else:
            movies = []
            note = f"未找到与「{keyword}」相关的影片"

        if movies:
            self._view_data[VIEW_SEARCH] = movies
            if self._view == VIEW_SEARCH:
                self._grid.set_movies(movies)
                self.statusBar().showMessage(note)
        elif self._view == VIEW_SEARCH:
            self._grid.show_message(note, retry=False)
            self.statusBar().showMessage(note)
        self._update_cache_hint(worker.from_cache)

    # ---------------------------------------------------------------- 通用失败

    def _on_load_fail(
        self, view: str, message: str, worker: FetchWorker, gen: int
    ) -> None:
        if gen != self._gen.get(view):
            return
        self._view_data.pop(view, None)
        text = f"{NAV_LABELS.get(view, '数据')}加载失败\n\n{message}"
        if self._view == view:
            self._grid.set_movies([], error=text)
        self.statusBar().showMessage(
            f"{NAV_LABELS.get(view, '数据')}加载失败：{message}"
        )
        self._update_cache_hint(worker.from_cache)

    # ---------------------------------------------------------------- 影片详情

    def _on_pick(self, brief: MovieBrief) -> None:
        self._detail_gen += 1
        gen = self._detail_gen
        self._detail.show_loading(brief)
        self._start(
            Task.DETAIL,
            (brief.id,),
            lambda payload, worker, g=gen: self._on_detail_ok(payload, worker, g),
            lambda message, worker, g=gen: self._on_detail_fail(message, worker, g),
        )

    def _on_detail_ok(self, payload, worker: FetchWorker, gen: int) -> None:
        if gen != self._detail_gen:
            return
        self._detail.show_detail(payload)
        self._update_cache_hint(worker.from_cache)

    def _on_detail_fail(self, message: str, worker: FetchWorker, gen: int) -> None:
        if gen != self._detail_gen:
            return
        self._detail.show_error(message)
        self._update_cache_hint(worker.from_cache)

    # ---------------------------------------------------------------- 购票

    def _on_ticket(self, brief: MovieBrief) -> None:
        city_name = self._city.name if self._city else ""
        if not disclaimer.ensure_ticket_consent(city_name, self):
            return
        QDesktopServices.openUrl(QUrl(brief.ticket_url))

    # ---------------------------------------------------------------- 工具菜单

    def _clear_cache(self) -> None:
        count = net.clear_cache()
        self._view_data.clear()
        QMessageBox.information(
            self, "清理缓存", f"已删除 {count} 个缓存文件。\n当前列表将重新加载。"
        )
        self._reload_current()

    def _reset_disclaimer(self) -> None:
        disclaimer.reset_disclaimer()
        QMessageBox.information(
            self, "购票免责声明", "已重置。下次点击「选座购票」时会再次弹出免责声明。"
        )

    def _toggle_theme(self) -> None:
        theme.set_theme(theme.next_theme())
        self._update_theme_action()
        self._refresh_separator_colors()

    def _update_theme_action(self) -> None:
        current = theme.saved_theme()
        self._act_theme.setText(
            "切换为浅色主题" if current == theme.DARK else "切换为深色主题"
        )

    def _refresh_separator_colors(self) -> None:
        accent = QColor(theme.colors()["accent"])
        model = self._city_combo.model()
        if model is None:
            return
        for row in range(model.rowCount()):
            item = model.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) is None:
                item.setForeground(accent)

    # ---------------------------------------------------------------- 状态与线程

    def _update_cache_hint(self, from_cache: bool) -> None:
        if from_cache:
            self._lbl_cache.setText("离线缓存数据，可能不是最新")
            self._lbl_cache.show()
        else:
            self._lbl_cache.hide()

    def _start(self, task: Task, args: tuple, on_ok, on_fail) -> None:
        worker = FetchWorker(task, *args, parent=self)
        key = id(worker)
        self._workers[key] = worker

        def handle_ok(payload, w=worker, k=key) -> None:
            self._workers.pop(k, None)
            try:
                on_ok(payload, w)
            finally:
                w.deleteLater()

        def handle_fail(message: str, w=worker, k=key) -> None:
            self._workers.pop(k, None)
            try:
                on_fail(message, w)
            finally:
                w.deleteLater()

        worker.finished_ok.connect(handle_ok)
        worker.failed.connect(handle_fail)
        worker.start()
