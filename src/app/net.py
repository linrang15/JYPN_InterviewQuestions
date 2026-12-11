"""网络层：统一的 HTTP 出口，负责 UA/Referer、超时、重试、限速与本地缓存。

约定：
- “拿到原始文本/JSON”，不做业务解析（解析在 douban.py）。
- 任何网络异常都收敛为 DoubanNetError，界面层只需展示 str(e)。
- 缓存优先：命中新鲜缓存直接返回；网络失败时回落到过期缓存，保证离线可用。
"""
from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests

# ---------------------------------------------------------------- 常量

DEFAULT_TIMEOUT = 10          # 单次请求超时（秒）
MAX_RETRIES = 3               # 含首次在内的最大尝试次数
BACKOFF_BASE = 0.8            # 退避基数：0.8 / 1.6 / 3.2
MIN_INTERVAL = 0.5            # 两次请求最小间隔，避免触发反爬
FRESH_TTL = 6 * 3600          # 缓存新鲜期 6 小时

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
REFERER = "https://movie.douban.com/"
MOBILE_REFERER = "https://m.douban.com/"

RETRY_STATUS = {418, 429, 500, 502, 503, 504}   # 这些状态码值得重试


class DoubanNetError(Exception):
    """网络层统一异常，message 可直接展示给用户。"""


# ---------------------------------------------------------------- 数据来源标记

# 各 worker 线程并发取数，来源标记必须按线程隔离，避免读到别的请求留下的值。
_local = threading.local()


def last_response_from_cache() -> bool:
    """当前线程上一次取数是否回落到过期缓存（界面据此提示“当前为离线缓存数据”）。"""
    return bool(getattr(_local, "from_cache", False))


def _mark_cache_used(used: bool) -> None:
    _local.from_cache = used


# ---------------------------------------------------------------- 数据目录

def app_dir() -> Path:
    """应用数据目录：Windows 用 LOCALAPPDATA，其它平台用 ~/.local/share。"""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    else:
        base = os.path.join(os.path.expanduser("~"), ".local", "share")
    path = Path(base) / "DoubanTools"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_dir() -> Path:
    """缓存目录，与日志文件同在 app_dir() 下。"""
    path = app_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_path(key: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in key)
    return _cache_dir() / f"{safe}.json"


def _read_cache(key: str) -> Optional[Dict[str, Any]]:
    path = _cache_path(key)
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None            # 缓存损坏就当没有，不影响主流程


def _write_cache(key: str, payload: Any) -> None:
    path = _cache_path(key)
    try:
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "data": payload}, f, ensure_ascii=False)
        os.replace(tmp, path)  # 原子替换，避免写一半被读到
    except OSError:
        pass                   # 缓存写失败不算错误


def clear_cache() -> int:
    """清空缓存，返回删除的文件数（设置页“清理缓存”会调用）。"""
    n = 0
    for p in _cache_dir().glob("*.json"):
        try:
            p.unlink()
            n += 1
        except OSError:
            pass
    return n


# ---------------------------------------------------------------- 客户端

class HttpClient:
    """带重试、限速与缓存的 HTTP 客户端。"""

    def __init__(self, referer: str = REFERER, timeout: int = DEFAULT_TIMEOUT):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": UA,
            "Referer": referer,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
        })
        self._last_ts = 0.0
        self._lock = threading.Lock()

    # -- 内部：限速 + 重试
    def _throttle(self) -> None:
        # 同一客户端可能被多个 worker 线程使用，加锁保证请求间隔真正串行
        with self._lock:
            wait = MIN_INTERVAL - (time.time() - self._last_ts)
            if wait > 0:
                time.sleep(wait)
            self._last_ts = time.time()

    def _request(self, url: str, params: Optional[Dict[str, Any]] = None) -> str:
        last_err = ""
        for attempt in range(1, MAX_RETRIES + 1):
            self._throttle()
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
                if resp.status_code == 200:
                    return resp.text
                last_err = f"HTTP {resp.status_code}"
                if resp.status_code not in RETRY_STATUS:
                    break        # 4xx 里除 418/429 外重试无意义
            except requests.Timeout:
                last_err = "请求超时"
            except requests.ConnectionError:
                last_err = "网络连接失败"
            except requests.RequestException as exc:
                last_err = f"请求异常：{exc.__class__.__name__}"
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE * (2 ** (attempt - 1)) + random.random() * 0.3)
        raise DoubanNetError(f"{last_err}（{url}）")

    # -- 对外：文本
    def get_text(self, url: str, params: Optional[Dict[str, Any]] = None,
                 cache_key: Optional[str] = None, fresh_ttl: int = FRESH_TTL) -> str:
        """取页面/接口文本。cache_key 给定时启用缓存与离线兜底。"""
        if cache_key:
            hit = _read_cache(cache_key)
            if hit and time.time() - hit.get("ts", 0) < fresh_ttl:
                _mark_cache_used(False)
                return hit["data"]
        try:
            text = self._request(url, params)
        except DoubanNetError:
            if cache_key:
                hit = _read_cache(cache_key)
                if hit:
                    _mark_cache_used(True)
                    return hit["data"]      # 离线兜底：宁可旧数据也不崩
            raise
        _mark_cache_used(False)
        if cache_key:
            _write_cache(cache_key, text)
        return text

    # -- 对外：JSON
    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None,
                 cache_key: Optional[str] = None, fresh_ttl: int = FRESH_TTL) -> Any:
        text = self.get_text(url, params, cache_key, fresh_ttl)
        try:
            return json.loads(text)
        except ValueError as exc:
            # 豆瓣被反爬时会返回 HTML 而不是 JSON，这里给出可读提示
            raise DoubanNetError(f"返回内容不是 JSON，可能触发了反爬校验（{url}）") from exc

    # -- 对外：二进制（海报等图片）
    def get_bytes(self, url: str, cache_key: Optional[str] = None) -> bytes:
        _mark_cache_used(False)
        if cache_key:
            path = _cache_dir() / f"img_{cache_key}.bin"
            if path.exists():
                try:
                    return path.read_bytes()
                except OSError:
                    pass
        try:
            resp = self.session.get(url, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.content
        except requests.RequestException as exc:
            raise DoubanNetError(f"图片下载失败：{exc.__class__.__name__}") from exc
        if cache_key:
            try:
                (_cache_dir() / f"img_{cache_key}.bin").write_bytes(data)
            except OSError:
                pass
        return data


# ---------------------------------------------------------------- 预置客户端

_web = HttpClient(referer=REFERER)
_mobile = HttpClient(referer=MOBILE_REFERER)


def web_client() -> HttpClient:
    """PC 站客户端（城市页、搜索、榜单）。"""
    return _web


def mobile_client() -> HttpClient:
    """移动端客户端（详情页走 m.douban.com，PC 详情页会被 302 到反爬页）。"""
    return _mobile
