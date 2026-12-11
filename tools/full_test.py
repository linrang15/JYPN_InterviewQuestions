#!/usr/bin/env python3
"""全量功能测试：网络层、数据层、UI 主流程、离线兜底与启动方式。

运行（需要联网；UI 使用 offscreen，不会弹窗）：
    python tools/full_test.py

测试使用临时 HOME / LOCALAPPDATA，不会读写本机真实缓存和设置。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# ---- 隔离应用数据目录与设置，必须在导入 Qt / app 之前完成
TEST_HOME = Path(tempfile.mkdtemp(prefix="douban-fulltest-"))
os.environ["HOME"] = str(TEST_HOME)
os.environ["XDG_CONFIG_HOME"] = str(TEST_HOME / ".config")
os.environ["XDG_DATA_HOME"] = str(TEST_HOME / ".local" / "share")
if os.name == "nt":
    os.environ["APPDATA"] = str(TEST_HOME / "AppData" / "Roaming")
    os.environ["LOCALAPPDATA"] = str(TEST_HOME / "AppData" / "Local")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import requests  # noqa: E402
from PySide6.QtCore import QPropertyAnimation, QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QScrollArea  # noqa: E402

QSettings.setDefaultFormat(QSettings.Format.IniFormat)

from app import douban, net  # noqa: E402
from app.models import City, MovieBrief, MovieDetail  # noqa: E402
from app.ui import disclaimer  # noqa: E402
from app.ui import main_window as mw  # noqa: E402
from app.ui import theme  # noqa: E402
from app.ui.glow_button import GlowButton  # noqa: E402
from app.ui.main_window import (  # noqa: E402
    VIEW_NOWPLAYING, VIEW_RANK, VIEW_SEARCH, MainWindow, _city_sort_key,
)

RESULTS: list[tuple[str, str, str]] = []
APP: QApplication | None = None


def check(name: str, ok: bool, detail: str = "") -> bool:
    kind = "PASS" if ok else "FAIL"
    RESULTS.append((kind, name, detail))
    print(f"[{kind}] {name}" + (f"  ({detail})" if detail else ""), flush=True)
    return bool(ok)


def skip(name: str, why: str) -> None:
    RESULTS.append(("SKIP", name, why))
    print(f"[SKIP] {name}  ({why})", flush=True)


class FakeResponse:
    def __init__(self, status: int = 200, text: str = "ok"):
        self.status_code = status
        self.text = text


def make_client() -> net.HttpClient:
    client = net.HttpClient()
    client._throttle = lambda: None
    return client


# ---------------------------------------------------------------- 网络层

def test_network_layer() -> None:
    check("数据层：评分 0 归一为空串",
          douban._clean_rate("0") == "" and douban._clean_rate("8.3") == "8.3")

    calls: list[int] = []

    def get_500(*_a, **_k):
        calls.append(1)
        return FakeResponse(500)

    client = make_client()
    with mock.patch.object(net, "BACKOFF_BASE", 0), \
            mock.patch.object(net.random, "random", return_value=0.0), \
            mock.patch.object(client.session, "get", side_effect=get_500):
        raised = False
        try:
            client._request("https://example.invalid/retry")
        except net.DoubanNetError:
            raised = True
    check("网络层：500 按 MAX_RETRIES 重试后失败",
          raised and len(calls) == net.MAX_RETRIES, f"{len(calls)} 次")

    calls = []

    def get_404(*_a, **_k):
        calls.append(1)
        return FakeResponse(404)

    client = make_client()
    with mock.patch.object(client.session, "get", side_effect=get_404):
        raised = False
        try:
            client._request("https://example.invalid/404")
        except net.DoubanNetError:
            raised = True
    check("网络层：404 不重试", raised and len(calls) == 1, f"{len(calls)} 次")

    client = make_client()
    effects = [requests.Timeout(), requests.Timeout(), FakeResponse(200, "payload")]
    with mock.patch.object(net, "BACKOFF_BASE", 0), \
            mock.patch.object(net.random, "random", return_value=0.0), \
            mock.patch.object(client.session, "get", side_effect=effects):
        text = client._request("https://example.invalid/timeout")
    check("网络层：超时后重试成功", text == "payload")

    # 限速锁：3 个线程并发进入，应被串行成约 1s
    client = net.HttpClient()
    client._last_ts = 0.0
    threads = [threading.Thread(target=client._throttle) for _ in range(3)]
    start = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - start
    check("网络层：限速在多线程下串行", elapsed >= 0.85, f"{elapsed:.2f}s")

    client = make_client()
    calls = []

    def get_text(*_a, **_k):
        calls.append(1)
        return FakeResponse(200, "cached-text")

    with mock.patch.object(client.session, "get", side_effect=get_text):
        first = client.get_text("https://example.invalid/cache", cache_key="unit:fresh")
        second = client.get_text("https://example.invalid/cache", cache_key="unit:fresh")
    check("网络层：新鲜缓存命中且不发起请求",
          first == second == "cached-text" and len(calls) == 1,
          f"{len(calls)} 次请求")
    check("网络层：新鲜缓存不标记为离线数据",
          net.last_response_from_cache() is False)

    path = net._cache_path("unit:fresh")
    obj = json.loads(path.read_text(encoding="utf-8"))
    obj["ts"] = 0
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    with mock.patch.object(client, "_request",
                           side_effect=net.DoubanNetError("测试断网")):
        fallback = client.get_text("https://example.invalid/cache",
                                   cache_key="unit:fresh")
    check("网络层：请求失败回落过期缓存",
          fallback == "cached-text" and net.last_response_from_cache() is True)

    client = make_client()
    with mock.patch.object(client, "_request", return_value="<html>反爬页</html>"):
        raised = False
        try:
            client.get_json("https://example.invalid/json")
        except net.DoubanNetError as exc:
            raised = "反爬" in str(exc)
    check("网络层：非 JSON 响应给出反爬提示", raised)

    removed = net.clear_cache()
    check("网络层：clear_cache 删除 JSON 缓存",
          removed >= 1 and not list(net._cache_dir().glob("*.json")),
          f"删除 {removed} 个")


# ---------------------------------------------------------------- UI 工具

def wait_until(pred, timeout: float = 45.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if APP is not None:
            APP.processEvents()
        try:
            if pred():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    if APP is not None:
        APP.processEvents()
    try:
        return bool(pred())
    except Exception:
        return False


def wait_idle(window: MainWindow, timeout: float = 45.0) -> bool:
    return wait_until(lambda: not window._workers, timeout)


def rows(window: MainWindow) -> int:
    return window._grid._model.rowCount()


def stale_cache(key: str) -> bool:
    path = net._cache_path(key)
    if not path.exists():
        return False
    obj = json.loads(path.read_text(encoding="utf-8"))
    obj["ts"] = 0
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return True


def test_startup(app: QApplication, window: MainWindow) -> None:
    ok = wait_until(
        lambda: len(window._cities) >= 300
        and window._city is not None
        and not window._workers
        and len(window._view_data.get(VIEW_NOWPLAYING, [])) > 0,
        60,
    )
    check("启动：加载城市与当前城市热映列表", ok,
          f"城市 {len(window._cities)}，热映 {rows(window)}")
    if not ok:
        return

    check("启动：城市数不少于 300", len(window._cities) >= 300,
          f"{len(window._cities)} 个")
    selectable = sum(1 for i in range(window._city_combo.count())
                     if window._city_combo.itemData(i) is not None)
    check("启动：下拉可选城市数与数据一致",
          selectable == len(window._cities), f"{selectable} 个")
    movies = window._view_data[VIEW_NOWPLAYING]
    check("热映：条目具备 id/片名",
          all(m.id and m.title for m in movies), f"{len(movies)} 部")
    check("热映：存在海报地址", any(m.cover for m in movies))
    check("热映：存在评分数据", any(m.rate for m in movies))
    check("启动：在线数据不显示离线提示",
          not window._lbl_cache.isVisible())

    poster = next((m for m in movies if m.cover), None)
    if poster:
        candidates = [m for m in movies if m.cover][:6]
        need = max(1, len(candidates) - 1)
        # 图片 CDN 偶发断流：对失败项重试加载（load 内部对在下载中的 key 去重）
        loaded = False
        end = time.time() + 90
        while time.time() < end:
            APP.processEvents()
            if sum(1 for m in candidates
                   if window._loader.pixmap(m.id) is not None) >= need:
                loaded = True
                break
            for m in candidates:
                if window._loader.pixmap(m.id) is None:
                    window._loader.load(m.id, m.cover)
            time.sleep(0.2)
        count = sum(1 for m in candidates if window._loader.pixmap(m.id) is not None)
        check("海报：异步下载进入内存缓存", loaded and count >= need,
              f"{count}/{len(candidates)} 张")
    else:
        skip("海报：异步下载进入内存缓存", "本次热映无海报地址")


def test_city(app: QApplication, window: MainWindow) -> None:
    target = "guangzhou" if window._city.uid != "guangzhou" else "beijing"
    index = window._city_combo.findData(target)
    window._city_combo.setCurrentIndex(index)
    window._on_city_activated(index)
    ok = wait_until(
        lambda: window._city.uid == target
        and not window._workers
        and len(window._view_data.get(VIEW_NOWPLAYING, [])) > 0,
        60,
    )
    check("城市：切换后热映列表刷新", ok,
          f"{window._city.name} {rows(window)} 部")
    check("城市：状态栏显示当前城市", window._city.name in window.statusBar().currentMessage())
    check("城市：选择写入 QSettings",
          QSettings("DoubanTools", "DoubanMovie").value("ui/last_city") == target)

    completer = window._city_combo.completer()
    if completer is not None:
        completer.setCompletionPrefix("州")
        check("城市：下拉支持包含匹配过滤", completer.completionCount() > 0,
              f"匹配 {completer.completionCount()} 个")
    else:
        check("城市：下拉支持包含匹配过滤", False, "缺少 completer")

    before = window._city.name
    window._city_combo.setEditText("不存在的城市xyz")
    window._commit_city_text()
    check("城市：输入无效城市给出提示并恢复",
          "未找到城市" in window.statusBar().currentMessage()
          and window._city_combo.currentText() == before)


def test_rank(app: QApplication, window: MainWindow) -> None:
    window._nav_buttons[VIEW_RANK].click()
    ok = wait_until(
        lambda: window._view == VIEW_RANK and not window._workers
        and len(window._view_data.get(VIEW_RANK, [])) > 0,
        60,
    )
    check("榜单：切换到高分评选并加载", ok, f"{rows(window)} 部")
    check("榜单：分类下拉仅在榜单页显示", window._tag_combo.isVisible())
    movies = window._view_data.get(VIEW_RANK, [])
    check("榜单：默认返回 20 部", len(movies) == 20, f"{len(movies)} 部")
    rates = [float(m.rate) for m in movies if m.rate]
    check("榜单：按评分降序排列",
          bool(rates) and rates == sorted(rates, reverse=True),
          f"首 {rates[0] if rates else '-'} / 末 {rates[-1] if rates else '-'}")

    for tag in ("华语", "欧美", "热门"):
        window._tag_combo.setCurrentText(tag)
        ok = wait_until(
            lambda t=tag: window._tag_combo.currentText() == t
            and not window._workers
            and len(window._view_data.get(VIEW_RANK, [])) > 0
            and f"「{t}」" in window.statusBar().currentMessage(),
            60,
        )
        check(f"榜单：切换分类「{tag}」", ok and rows(window) == 20,
              f"{rows(window)} 部")

    window._nav_buttons[VIEW_NOWPLAYING].click()
    app.processEvents()
    check("导航：切回正在热映复用内存数据",
          window._view == VIEW_NOWPLAYING and rows(window) == len(
              window._view_data.get(VIEW_NOWPLAYING, [])))


def test_city_sorting(window: MainWindow) -> None:
    model = window._city_combo.model()
    letters = []
    disabled_ok = True
    for row in range(model.rowCount()):
        item = model.item(row)
        if item.data(Qt.ItemDataRole.UserRole) is None:
            letters.append(item.text())
            if item.flags() != Qt.ItemFlag.NoItemFlags:
                disabled_ok = False
    check("城市：按拼音首字母分组插入字母行",
          letters == sorted(set(letters)) and len(letters) >= 10,
          f"{len(letters)} 组：{''.join(letters[:8])}…")
    check("城市：字母分组行不可选", disabled_ok)
    check("城市：列表按拼音排序",
          window._cities == sorted(window._cities, key=_city_sort_key))
    check("城市：首个城市落在首字母组",
          bool(letters) and mw._city_letter(window._cities[0].name) == letters[0])


def test_theme(app: QApplication, window: MainWindow) -> None:
    check("主题：默认深色", theme.saved_theme() == theme.DARK)
    window._toggle_theme()
    app.processEvents()
    check("主题：可切换到浅色", theme.saved_theme() == theme.LIGHT)
    win_color = app.palette().color(app.palette().ColorRole.Window).name()
    check("主题：浅色调色板生效",
          win_color.lower() == theme.COLORS[theme.LIGHT]["window"].lower(), win_color)
    check("主题：浅色 QSS 生效",
          theme.COLORS[theme.LIGHT]["window"] in app.styleSheet())
    check("主题：菜单文案随主题更新", "深色" in window._act_theme.text())
    window._toggle_theme()
    app.processEvents()
    check("主题：切回深色并持久化",
          theme.saved_theme() == theme.DARK
          and QSettings("DoubanTools", "DoubanMovie").value("ui/theme") == theme.DARK)


def do_search(window: MainWindow, keyword: str) -> None:
    window._search_edit.setText(keyword)
    window._on_search()


def test_search(app: QApplication, window: MainWindow) -> None:
    do_search(window, "")
    check("搜索：空关键词给出提示",
          "请输入片名" in window.statusBar().currentMessage())

    do_search(window, "流浪地球")
    ok = wait_idle(window, 60)
    app.processEvents()
    status = window.statusBar().currentMessage()
    check("搜索：全站关键词有结果", ok and rows(window) > 0,
          f"{rows(window)} 条，{status}")
    check("搜索：状态栏说明城市过滤情况",
          ("当前城市匹配" in status) or ("全站" in status), status)

    do_search(window, "zzzzzzzzzz")
    ok = wait_idle(window, 90)
    app.processEvents()
    loading = "正在搜索" in window._grid._lbl_msg.text()
    stack = window._grid._stack.currentIndex()
    check("搜索：无匹配/模糊结果均能结束加载且不崩溃",
          ok and ((rows(window) > 0 and stack == 0)
                  or (rows(window) == 0 and stack == 1 and not loading)),
          f"ok={ok} 行数={rows(window)} stack={stack} 提示={window._grid._lbl_msg.text()[:40]}")

    # 确定性验证三分支：本城命中 / 全站回退 / 完全无结果
    city_movie = window._view_data[VIEW_NOWPLAYING][0]
    other = MovieBrief(id="99999999", title="仅全站存在的影片")
    seq = [city_movie, other]

    with mock.patch.object(douban, "search", side_effect=lambda kw, limit=30: list(seq)):
        do_search(window, "确定性关键字")
        wait_idle(window, 30)
        if APP is not None:
            APP.processEvents()
        check("搜索：优先按当前城市热映过滤",
              rows(window) == 1
              and window._grid._model.item_at(0).id == city_movie.id
              and "当前城市匹配 1 部" in window.statusBar().currentMessage(),
              window.statusBar().currentMessage())

        seq = [other]
        do_search(window, "确定性关键字")
        wait_idle(window, 30)
        if APP is not None:
            APP.processEvents()
        check("搜索：本城无匹配时回退全站并提示",
              rows(window) == 1
              and "全站搜索结果" in window.statusBar().currentMessage(),
              window.statusBar().currentMessage())

        seq = []
        do_search(window, "确定性空结果")
        wait_idle(window, 30)
        if APP is not None:
            APP.processEvents()
        check("搜索：完全无结果时展示空态",
              window._grid._stack.currentIndex() == 1
              and "未找到" in window._grid._lbl_msg.text())

    do_search(window, "流浪地球")
    wait_idle(window, 60)


def make_detail(movie_id: str, title: str) -> MovieDetail:
    brief = MovieBrief(id=movie_id, title=title, rate="8.0")
    return MovieDetail(
        brief=brief,
        intro="测试简介",
        directors=["测试导演"],
        actors=["测试演员"],
        genres=["剧情"],
        countries=["中国大陆"],
        pubdate=["2026-01-01"],
        rating_value="8.0",
        rating_count="100",
    )


def test_detail(app: QApplication, window: MainWindow) -> None:
    window._nav_buttons[VIEW_NOWPLAYING].click()
    app.processEvents()
    item = window._view_data[VIEW_NOWPLAYING][0]
    window._on_pick(item)
    ok = wait_until(
        lambda: not window._workers
        and window._detail._stack.currentIndex() == 1
        and window._detail.current_brief() is not None
        and window._detail.current_brief().id == item.id,
        60,
    )
    check("详情：点击卡片加载成功", ok, item.title)
    if ok:
        check("详情：标题/评分/元信息已渲染",
              bool(window._detail._lbl_title.text())
              and bool(window._detail._lbl_rate.text())
              and "正在获取详情" not in window._detail._lbl_meta.text(),
              window._detail._lbl_meta.text())
        check("详情：演职员信息已渲染",
              window._detail._lbl_credits.text().startswith("导演:"))
        check("详情：购票按钮可用", window._detail._btn_ticket.isEnabled())
        check("详情：简介区域整宽展开",
              (intro := window._detail.findChild(QScrollArea, "introScroll")) is not None
              and intro.width() > 300,
              f"{intro.width() if intro else 0}px")
        check("购票按钮：使用流动光环按钮",
              isinstance(window._detail._btn_ticket, GlowButton))
        check("购票按钮：光环动画运行中",
              window._detail._btn_ticket._anim.state()
              == QPropertyAnimation.State.Running)

    # 快速连点：旧响应必须被丢弃
    old_id, new_id = "22000001", "22000002"

    def fake_detail(movie_id: str) -> MovieDetail:
        if str(movie_id) == old_id:
            time.sleep(1.0)
            return make_detail(old_id, "旧详情")
        return make_detail(new_id, "新详情")

    with mock.patch.object(douban, "detail", side_effect=fake_detail):
        window._on_pick(MovieBrief(id=old_id, title="旧详情"))
        window._on_pick(MovieBrief(id=new_id, title="新详情"))
        ok = wait_until(
            lambda: not window._workers
            and window._detail.current_brief() is not None
            and window._detail.current_brief().id == new_id,
            30,
        )
    check("详情：快速连点以最新一次为准", ok,
          window._detail._lbl_title.text())

    def fail_detail(movie_id: str) -> MovieDetail:
        raise net.DoubanNetError("测试详情失败")

    with mock.patch.object(douban, "detail", side_effect=fail_detail):
        window._on_pick(MovieBrief(id="23000000", title="失败详情"))
        ok = wait_until(
            lambda: not window._workers
            and window._detail._stack.currentIndex() == 2,
            30,
        )
    check("详情：接口失败展示错误态",
          ok and "详情加载失败" in window._detail._lbl_error.text())

    # 恢复一个正常详情，供购票流程使用
    with mock.patch.object(douban, "detail",
                           return_value=make_detail(new_id, "新详情")):
        window._on_pick(MovieBrief(id=new_id, title="新详情"))
        wait_until(lambda: not window._workers
                   and window._detail._stack.currentIndex() == 1
                   and window._detail._btn_ticket.isEnabled(), 30)
    app.processEvents()
    return item.id


class FakeDisclaimerDialog:
    mode = QDialog.Accepted
    remember_flag = True
    calls: list[str] = []

    def __init__(self, city_name: str = "", parent=None):
        FakeDisclaimerDialog.calls.append(city_name)
        self.city = city_name

    def exec(self) -> int:
        return FakeDisclaimerDialog.mode

    def remember(self) -> bool:
        return FakeDisclaimerDialog.remember_flag


def test_ticket(window: MainWindow) -> None:
    current = window._detail.current_brief()
    if current is None:
        check("购票：缺少当前详情", False)
        return

    disclaimer.reset_disclaimer()
    FakeDisclaimerDialog.calls = []
    FakeDisclaimerDialog.mode = QDialog.Rejected
    opened = mock.Mock(return_value=True)
    with mock.patch.object(disclaimer, "DisclaimerDialog", FakeDisclaimerDialog), \
            mock.patch.object(mw.QDesktopServices, "openUrl", opened):
        window._detail._btn_ticket.click()
        if APP is not None:
            APP.processEvents()
    check("购票：首次点击弹出免责声明，取消则不跳转",
          len(FakeDisclaimerDialog.calls) == 1 and not opened.called)
    check("购票：免责声明携带当前城市",
          FakeDisclaimerDialog.calls and FakeDisclaimerDialog.calls[0] == window._city.name,
          str(FakeDisclaimerDialog.calls))

    FakeDisclaimerDialog.calls = []
    FakeDisclaimerDialog.mode = QDialog.Accepted
    FakeDisclaimerDialog.remember_flag = True
    opened = mock.Mock(return_value=True)
    with mock.patch.object(disclaimer, "DisclaimerDialog", FakeDisclaimerDialog), \
            mock.patch.object(mw.QDesktopServices, "openUrl", opened):
        window._detail._btn_ticket.click()
        if APP is not None:
            APP.processEvents()
        first_url = opened.call_args.args[0].toString() if opened.called else ""
        window._detail._btn_ticket.click()
        if APP is not None:
            APP.processEvents()
    check("购票：同意后跳转豆瓣购票地址",
          opened.call_count == 2
          and "ticket/redirect" in first_url
          and f"movie_id={current.id}" in first_url,
          first_url)
    check("购票：勾选总是允许后不再弹窗",
          len(FakeDisclaimerDialog.calls) == 1, f"{len(FakeDisclaimerDialog.calls)} 次")
    check("购票：同意状态写入 QSettings", disclaimer.is_disclaimer_passed())

    disclaimer.reset_disclaimer()
    check("购票：可重置免责声明", not disclaimer.is_disclaimer_passed())


def test_offline_fallback(app: QApplication, window: MainWindow, detail_id: str) -> None:
    web = net.web_client()
    mobile = net.mobile_client()
    web_orig, mobile_orig = web._request, mobile._request

    def stale_all() -> list[str]:
        missing = []
        keys = [
            "cities:all",
            f"nowplaying:{window._city.uid}",
            "rank:热门",
            "search:流浪地球",
        ]
        if detail_id:
            keys.append(f"detail:{detail_id}")
        for key in keys:
            if not stale_cache(key):
                missing.append(key)
        return missing

    missing = stale_all()
    check("缓存：各接口均产生本地缓存", not missing, ", ".join(missing) or "齐全")

    def fail(*_a, **_k):
        raise net.DoubanNetError("测试断网")

    web._request = fail
    mobile._request = fail
    got: dict[str, bool] = {}
    try:
        got["cities"] = bool(douban.cities())
        got["nowplaying"] = bool(douban.nowplaying(window._city.uid))
        got["rank"] = bool(douban.rank("热门"))
        got["search"] = bool(douban.search("流浪地球"))
        if detail_id:
            got["detail"] = bool(douban.detail(detail_id))
    except Exception as exc:
        got["error"] = False
        print(f"  断网回落调用异常：{exc}", flush=True)
    finally:
        web._request = web_orig
        mobile._request = mobile_orig
    check("缓存：断网时各接口均回落到缓存",
          bool(got) and all(got.values()), str(got))

    # UI 层：热映在线缓存过期 + 断网 => 旧数据 + 提示，不崩溃
    if not stale_cache(f"nowplaying:{window._city.uid}"):
        skip("离线：热映列表回落缓存", "缺少热映缓存")
    else:
        web._request = fail
        try:
            window._set_view(VIEW_NOWPLAYING, force_reload=True)
            ok = wait_until(
                lambda: not window._workers and rows(window) > 0, 60)
        finally:
            web._request = web_orig
        if APP is not None:
            APP.processEvents()
        check("离线：热映列表回落缓存且界面不崩", ok,
              f"{rows(window)} 部")
        check("离线：状态栏显示缓存提示",
              window._lbl_cache.isVisible()
              and "离线缓存" in window._lbl_cache.text(),
              window._lbl_cache.text())

    # UI 层：无缓存的冷启动断网 => 错误态 + 重试按钮
    net._cache_path("nowplaying:tianjin").unlink(missing_ok=True)
    window._city = City(uid="tianjin", name="天津")
    web._request = fail
    try:
        window._load_nowplaying()
        ok = wait_until(
            lambda: not window._workers
            and window._grid._stack.currentIndex() == 1
            and "加载失败" in window._grid._lbl_msg.text(),
            60,
        )
    finally:
        web._request = web_orig
    app.processEvents()
    check("离线：无缓存时展示错误态与重试按钮",
          ok and window._grid._btn_retry.isVisible(),
          window._grid._lbl_msg.text())

    window._load_nowplaying()
    ok = wait_until(lambda: not window._workers and rows(window) > 0, 60)
    check("离线：网络恢复后重新加载成功",
          ok and "天津" in window.statusBar().currentMessage(),
          window.statusBar().currentMessage())


def test_menu_and_settings(app: QApplication, window: MainWindow) -> None:
    with mock.patch.object(QMessageBox, "information", return_value=QMessageBox.Ok), \
            mock.patch.object(window, "_reload_current"):
        window._clear_cache()
    check("工具菜单：清理缓存删除全部 JSON",
          not list(net._cache_dir().glob("*.json")))

    with mock.patch.object(QMessageBox, "information", return_value=QMessageBox.Ok):
        window._reset_disclaimer()
    check("工具菜单：重置免责声明", not disclaimer.is_disclaimer_passed())

    window._city_combo.setEditText("广州")
    window._commit_city_text()
    ok = wait_until(
        lambda: window._city.uid == "guangzhou"
        and not window._workers
        and len(window._view_data.get(VIEW_NOWPLAYING, [])) > 0,
        60,
    )
    check("设置：切换广州用于持久化验证", ok, window._city.name)

    settings = QSettings("DoubanTools", "DoubanMovie")
    check("设置：最后城市已保存",
          settings.value("ui/last_city") == "guangzhou",
          str(settings.value("ui/last_city")))

    window.close()
    app.processEvents()
    check("设置：关闭时保存窗口几何",
          settings.value("ui/geometry") is not None)

    window2 = MainWindow()
    window2.show()
    ok = wait_until(
        lambda: not window2._workers
        and len(window2._view_data.get(VIEW_NOWPLAYING, [])) > 0,
        60,
    )
    check("设置：重启后恢复上次城市",
          ok and window2._city.uid == "guangzhou",
          f"{window2._city.name if window2._city else '-'}")
    window2.close()
    app.processEvents()


def test_launch_modes() -> None:
    if os.name == "nt":
        skip("启动：两种入口方式", "Windows 原生 QSettings 不便隔离，改由 exe 实测覆盖")
        return

    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["HOME"] = str(TEST_HOME)

    def run(cmd: list[str], cwd: Path, label: str) -> None:
        out = ""
        still_running = False
        try:
            proc = subprocess.run(
                cmd, cwd=str(cwd), env=env, capture_output=True,
                text=True, timeout=7,
            )
            out = (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired as exc:
            still_running = True
            raw = (exc.stdout or "") + (exc.stderr or "")
            out = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        check(f"启动：{label} 正常运行",
              still_running and "Traceback (most recent call last)" not in out,
              "运行 7s 未退出" if still_running else out[-200:])

    run([sys.executable, "src/app/main.py"], ROOT, "python src/app/main.py")
    log_path = net.app_dir() / "app.log"
    exists = log_path.exists()
    body = log_path.read_text(encoding="utf-8", errors="replace") if exists else ""
    check("启动：日志文件创建并写入启动记录",
          exists and "启动豆瓣热映" in body, str(log_path))
    run([sys.executable, "-m", "app.main"], ROOT / "src", "python -m app.main")


def main() -> int:
    global APP
    print(f"测试隔离目录：{TEST_HOME}", flush=True)
    test_network_layer()

    APP = QApplication([])
    app = APP
    window = MainWindow()
    window.show()
    app.processEvents()
    try:
        test_startup(app, window)
        if window._city is None or not window._view_data.get(VIEW_NOWPLAYING):
            check("前置条件：启动数据可用", False, "后续 UI 测试无法继续")
        else:
            test_city(app, window)
            test_city_sorting(window)
            test_rank(app, window)
            test_search(app, window)
            detail_id = test_detail(app, window)
            test_ticket(window)
            test_theme(app, window)
            test_offline_fallback(app, window, detail_id)
            test_menu_and_settings(app, window)
        test_launch_modes()
    finally:
        try:
            window.close()
            window2_alive = [
                w for w in app.topLevelWidgets()
                if isinstance(w, MainWindow) and w.isVisible()
            ]
            for w in window2_alive:
                w.close()
        except Exception:
            pass
        if APP is not None:
            APP.processEvents()

    passed = sum(1 for k, _, _ in RESULTS if k == "PASS")
    failed = sum(1 for k, _, _ in RESULTS if k == "FAIL")
    skipped = sum(1 for k, _, _ in RESULTS if k == "SKIP")
    print("\n" + "=" * 60)
    print(f"测试结果：{passed} 通过，{failed} 失败，{skipped} 跳过")
    for kind, name, detail in RESULTS:
        if kind == "FAIL":
            print(f"  FAIL {name}  {detail}")
    print("=" * 60)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
