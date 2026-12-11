# -*- coding: utf-8 -*-
"""后台取数线程：把 douban 的阻塞调用移出 UI 线程。

net.py 内置限速与退避重试，最坏情况下单次请求可达十几秒，因此所有网络调用
都必须经由此处派发，禁止在 UI 线程直接调用 douban 的任何函数。

约定：
- 一个 FetchWorker 只跑一个任务，成功走 finished_ok，失败走 failed，两者互斥；
- 失败一律转成可读字符串，不让异常穿透线程（QThread 里抛异常会直接终止进程）；
- 调用方需持有 worker 引用，否则线程对象可能被提前回收。
"""
from __future__ import annotations

from enum import Enum, auto
from typing import Any, List, Optional

from PySide6.QtCore import QThread, Signal

from .. import douban, net
from ..models import City, MovieBrief, MovieDetail


class Task(Enum):
    """可派发的取数任务，与 douban 中的函数一一对应。"""

    CITIES = auto()      # douban.cities() -> List[City]
    NOWPLAYING = auto()  # douban.nowplaying(city_uid, limit) -> List[MovieBrief]
    RANK = auto()        # douban.rank(tag, limit) -> List[MovieBrief]
    SEARCH = auto()      # douban.search(keyword, limit) -> List[MovieBrief]
    DETAIL = auto()      # douban.detail(movie_id) -> MovieDetail
    COVER = auto()       # douban.cover_bytes(url, movie_id) -> bytes


class FetchWorker(QThread):
    """单次取数任务。

    参数按任务类型传入，与 Task 注释中的函数签名保持一致：
        Task.CITIES      无参
        Task.NOWPLAYING  (city_uid: str, limit: int = 0)
        Task.RANK        (tag: str = "热门", limit: int = 20)
        Task.SEARCH      (keyword: str, limit: int = 30)
        Task.DETAIL      (movie_id: str)
        Task.COVER       (url: str, movie_id: str = "")
    """

    finished_ok = Signal(object)  # List[City] / List[MovieBrief] / MovieDetail / bytes
    failed = Signal(str)

    def __init__(self, task: Task, *args: Any, parent: Optional[QThread] = None) -> None:
        super().__init__(parent)
        self._task = task
        self._args: tuple = args
        # 本次结果是否来自离线兜底缓存，run() 内紧跟取数写入，调用方读此属性
        self.from_cache: bool = False

    @property
    def task(self) -> Task:
        return self._task

    def run(self) -> None:
        try:
            payload = self._dispatch()
            # 紧跟取数读取，避免多任务交错时读到别的请求留下的标记
            self.from_cache = net.last_response_from_cache()
            self.finished_ok.emit(payload)
        except Exception as exc:  # 统一转成可读消息，不让异常穿透线程
            self.failed.emit(f"{type(exc).__name__}: {exc}")

    def _dispatch(self) -> Any:
        """按任务类型调用数据层，返回值原样交给 finished_ok。"""
        if self._task is Task.CITIES:
            return douban.cities()
        if self._task is Task.NOWPLAYING:
            city_uid = str(self._args[0]) if self._args else "beijing"
            limit = int(self._args[1]) if len(self._args) > 1 else 0
            return douban.nowplaying(city_uid, limit)
        if self._task is Task.RANK:
            tag = str(self._args[0]) if self._args else "热门"
            limit = int(self._args[1]) if len(self._args) > 1 else 20
            return douban.rank(tag, limit)
        if self._task is Task.SEARCH:
            keyword = str(self._args[0]) if self._args else ""
            limit = int(self._args[1]) if len(self._args) > 1 else 30
            return douban.search(keyword, limit)
        if self._task is Task.DETAIL:
            movie_id = str(self._args[0]) if self._args else ""
            if not movie_id.strip():
                raise ValueError("缺少影片 ID，无法取详情")
            return douban.detail(movie_id)
        if self._task is Task.COVER:
            url = str(self._args[0]) if self._args else ""
            movie_id = str(self._args[1]) if len(self._args) > 1 else ""
            return douban.cover_bytes(url, movie_id)
        raise ValueError(f"未知任务类型: {self._task}")


def briefs_of(payload: object) -> List[MovieBrief]:
    """把 finished_ok 的载荷统一成影片列表，便于调用方复用同一个槽。"""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, MovieBrief)]
    if isinstance(payload, MovieDetail):
        return [payload.brief]
    return []


def cities_of(payload: object) -> List[City]:
    """城市列表载荷的安全取值。"""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, City)]
    return []
