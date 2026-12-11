"""数据层：把豆瓣网页/接口解析成 models 中的对象。

解析依据（均为实测确认的真实结构）：
-- 城市清单：/cinema/nowplaying/{city}/ 页面内 <a class="city-item" ... uid="beijing">北京</a>
-- 正在热映：同页 <li id=".." class="list-item" data-title/data-score/data-star/data-release/
            data-duration/data-region/data-director/data-actors/data-votecount/data-subject>
            海报在同块内部的 <li class="poster"> 下的 <img src>
-- 搜索：/j/subject_suggest?q={kw} 返回 JSON 数组，字段 title/img/year/url
-- 榜单：/j/search_subjects 返回 {"subjects":[{id,title,rate,url,cover}]}
-- 详情：m.douban.com/rexxar/api/v2/movie/{id} 返回 title/year/rating/countries/
        pubdate/durations/directors/actors/genres/intro
注意：score/star/release/votecount 只有部分条目存在（未上映或数据缺失的影片没有），
     因此一律用 .get 取值，缺失留空，不抛错。
"""
from __future__ import annotations

import re
from typing import List
from urllib.parse import quote

from . import net
from .models import City, MovieBrief, MovieDetail

# ---------------------------------------------------------------- 正则（预编译）

# 城市项：<a class="city-item" href="javascript:;" id="108288" uid="beijing">北京</a>
RE_CITY = re.compile(
    r'class="city-item"[^>]*uid="(?P<uid>[^"]+)"[^>]*>(?P<name>[^<]+)</a>'
)

# 热映条目：<li id="36778103" class="list-item" data-title="..." ...>
RE_ITEM = re.compile(r'<li\b[^>]*\bclass="list-item"[^>]*>', re.S)
RE_ATTR = re.compile(r'data-([a-z]+)="([^"]*)"')

# 条目块内的海报：<li class="poster"> ... <img src="..." alt="片名" ...>
RE_POSTER = re.compile(r'<li class="poster">.*?<img[^>]+src="(?P<cover>[^"]+)"', re.S)

# 搜索结果里的影片 id：https://movie.douban.com/subject/35267224/
RE_SUBJECT_ID = re.compile(r'/subject/(\d+)')


def _attrs(block: str) -> dict:
    """把 <li ...> 上的 data-* 属性抽成 dict。"""
    return {k: v for k, v in RE_ATTR.findall(block)}


def _clean_rate(value) -> str:
    """豆瓣用 0 / 0.0 表示暂无评分，统一归一成空串。"""
    text = str(value or "").strip()
    try:
        return text if float(text) > 0 else ""
    except ValueError:
        return text


# ---------------------------------------------------------------- 城市

def cities() -> List[City]:
    """全部城市（去重后约 343 个），按页面出现顺序返回。"""
    html = net.web_client().get_text(
        "https://movie.douban.com/cinema/nowplaying/beijing/",
        cache_key="cities:all",
    )
    seen, out = set(), []
    for m in RE_CITY.finditer(html):
        uid = m.group("uid").strip()
        name = m.group("name").strip()
        if not uid or uid in seen:
            continue
        seen.add(uid)
        out.append(City(uid=uid, name=name))
    if not out:
        raise net.DoubanNetError("城市列表解析失败，页面结构可能已变更")
    return out


def default_city() -> City:
    """默认城市：取列表中的第一个（北京）。"""
    return cities()[0]


# ---------------------------------------------------------------- 正在热映

def nowplaying(city_uid: str = "beijing", limit: int = 0) -> List[MovieBrief]:
    """某城市正在热映列表。limit<=0 表示不截断。"""
    html = net.web_client().get_text(
        f"https://movie.douban.com/cinema/nowplaying/{city_uid}/",
        cache_key=f"nowplaying:{city_uid}",
    )
    out: List[MovieBrief] = []
    for m in RE_ITEM.finditer(html):
        a = _attrs(m.group(0))
        sid = a.get("subject", "").strip()
        if not sid:
            continue
        # 海报在条目块内部，取该块之后一小段窗口里的第一个 img
        tail = html[m.end():m.end() + 2000]
        pm = RE_POSTER.search(tail)
        out.append(MovieBrief(
            id=sid,
            title=a.get("title", "").strip(),
            rate=_clean_rate(a.get("score")),
            cover=pm.group("cover") if pm else "",
            year=a.get("release", "").strip(),
            duration=a.get("duration", "").strip(),
            release=a.get("release", "").strip(),
            vote_count=a.get("votecount", "").strip(),
            star=int(a.get("star") or 0),
            source="nowplaying",
        ))
    if limit > 0:
        out = out[:limit]
    return out


# ---------------------------------------------------------------- 搜索

def search(keyword: str, limit: int = 30) -> List[MovieBrief]:
    """按片名/别名搜索（全站范围，见 README 已知限制）。"""
    kw = keyword.strip()
    if not kw:
        return []
    # subject_suggest 自 2026-12 起对任意关键词返回空数组，改走 www 搜索卡片接口
    data = net.web_client().get_json(
        "https://www.douban.com/j/search_suggest",
        params={"q": kw},
        cache_key=f"search:{kw}",
    )
    out: List[MovieBrief] = []
    cards = data.get("cards") if isinstance(data, dict) else None
    for it in cards if isinstance(cards, list) else []:
        if it.get("type") != "movie":
            continue
        m = RE_SUBJECT_ID.search(it.get("url", "") or "")
        if not m:
            continue
        year = (it.get("year") or "").strip()
        head = (it.get("card_subtitle") or "").split("/")[0].strip()
        score = head[:-1] if head.endswith("分") else ""
        out.append(MovieBrief(
            id=m.group(1),
            title=(it.get("title") or "").strip(),
            rate=score if score.replace(".", "", 1).isdigit() else "",
            cover=(it.get("cover_url") or "").strip(),
            year=year,
            release=year,
            source="search",
        ))
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 榜单

RANK_TAGS = ("热门", "华语", "欧美")


def rank(tag: str = "热门", limit: int = 20) -> List[MovieBrief]:
    """高分评选榜单：热门 / 华语 / 欧美。"""
    if tag not in RANK_TAGS:
        tag = "热门"
    data = net.web_client().get_json(
        "https://movie.douban.com/j/search_subjects",
        params={"type": "movie", "tag": tag, "sort": "recommend",
                "page_limit": str(limit), "page_start": "0"},
        cache_key=f"rank:{tag}",
    )
    out: List[MovieBrief] = []
    for it in (data or {}).get("subjects", []):
        sid = str(it.get("id", "")).strip()
        if not sid:
            continue
        out.append(MovieBrief(
            id=sid,
            title=(it.get("title") or "").strip(),
            rate=_clean_rate(it.get("rate")),
            cover=(it.get("cover") or "").strip(),
            source="rank",
        ))
    return out


# ---------------------------------------------------------------- 详情

def detail(movie_id: str) -> MovieDetail:
    """影片详情，走移动端接口（PC 详情页会被 302 到反爬页）。"""
    mid = str(movie_id).strip()
    if not mid:
        raise net.DoubanNetError("影片 ID 为空")
    d = net.mobile_client().get_json(
        f"https://m.douban.com/rexxar/api/v2/movie/{mid}",
        params={"for_mobile": 1},
        cache_key=f"detail:{mid}",
    )
    if not isinstance(d, dict) or not d:
        raise net.DoubanNetError("影片详情为空，可能已下架")

    rating = d.get("rating") or {}
    rate_value = _clean_rate(rating.get("value"))
    brief = MovieBrief(
        id=mid,
        title=(d.get("title") or "").strip(),
        rate=rate_value,
        cover=(d.get("cover_url") or "").strip(),
        year=(d.get("year") or "").strip(),
        duration=" / ".join(d.get("durations") or []),
        release=(d.get("pubdate") or [""])[0],
        vote_count=str(d.get("count") or rating.get("count") or "").strip(),
        star=int(round(float(rate_value or 0) * 10)),
        source="detail",
    )
    return MovieDetail(
        brief=brief,
        intro=(d.get("intro") or "").strip(),
        directors=[x.get("name", "") for x in (d.get("directors") or []) if x.get("name")],
        actors=[x.get("name", "") for x in (d.get("actors") or []) if x.get("name")],
        genres=list(d.get("genres") or []),
        countries=list(d.get("countries") or []),
        languages=list(d.get("languages") or []),
        pubdate=list(d.get("pubdate") or []),
        rating_value=rate_value,
        rating_count=str(rating.get("count") or "").strip(),
        wish_count=str(d.get("wish_count") or "").strip(),
        cover=brief.cover,
        raw=d,
    )


# ---------------------------------------------------------------- 海报（供 UI 调用）

def cover_bytes(url: str, movie_id: str = "") -> bytes:
    """下载海报二进制，UI 层放进 QPixmap 显示。"""
    if not url:
        raise net.DoubanNetError("海报地址为空")
    key = f"cover:{movie_id or quote(url, safe='')}"
    return net.web_client().get_bytes(url, cache_key=key)
