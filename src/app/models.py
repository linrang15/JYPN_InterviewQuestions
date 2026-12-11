"""数据模型：把豆瓣返回的异构结构统一成界面可直接消费的对象。"""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class MovieBrief:
    """列表/搜索结果的最小信息集。"""
    id: str
    title: str
    rate: str = ""          # 评分，无评分时为空串
    cover: str = ""         # 海报地址
    year: str = ""
    duration: str = ""
    release: str = ""       # 上映日期
    vote_count: str = ""    # 评价人数
    star: int = 0           # 星级（0-100，豆瓣 allstar 用 45 表示 4.5 星）
    source: str = ""        # 数据来源标记：nowplaying / search / rank

    @property
    def url(self) -> str:
        return f"https://movie.douban.com/subject/{self.id}/"

    @property
    def ticket_url(self) -> str:
        """豆瓣选座购票跳转地址，最终由猫眼承接。"""
        return f"https://movie.douban.com/ticket/redirect/?movie_id={self.id}"


@dataclass
class MovieDetail:
    """详情页信息，字段缺失时保留空值而不是抛错。"""
    brief: MovieBrief
    intro: str = ""
    directors: List[str] = field(default_factory=list)
    actors: List[str] = field(default_factory=list)
    genres: List[str] = field(default_factory=list)
    countries: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)
    pubdate: List[str] = field(default_factory=list)
    rating_value: str = ""
    rating_count: str = ""
    wish_count: str = ""
    cover: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def headline(self) -> str:
        parts = [self.brief.title]
        if self.brief.year:
            parts.append(f"({self.brief.year})")
        return " ".join(parts)

    @property
    def meta_line(self) -> str:
        seg = []
        if self.genres:
            seg.append("/".join(self.genres[:3]))
        if self.brief.duration:
            seg.append(self.brief.duration)
        if self.countries:
            seg.append(self.countries[0])
        if self.pubdate:
            seg.append(self.pubdate[0])
        return "  ·  ".join(seg)

    @property
    def credits(self) -> str:
        d = "、".join(self.directors[:3]) or "未知"
        a = "、".join(self.actors[:4]) or "未知"
        return f"导演: {d}\n主演: {a}"


@dataclass
class City:
    uid: str
    name: str
