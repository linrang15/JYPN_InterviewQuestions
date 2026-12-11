"""离线解析回归：优先用抓好的 gz.html 验证解析规则，缺失时回退线上页面。

用法：
    python tools/check_parser.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from app import douban, net  # noqa: E402


def main() -> int:
    fixture = ROOT / "gz.html"
    if fixture.exists():
        html = fixture.read_text(encoding="utf-8", errors="ignore")
        client = net.web_client()
        client.get_text = lambda *args, **kwargs: html  # type: ignore[method-assign]
        source = "本地 gz.html"
    else:
        source = "线上页面"

    cities = douban.cities()
    movies = douban.nowplaying("guangzhou")

    print(f"数据来源：{source}")
    print(f"城市数：{len(cities)}（首个：{cities[0].name if cities else '无'}）")
    print(f"热映影片：{len(movies)} 部")
    for movie in movies[:3]:
        print(f"  - {movie.title} | 评分 {movie.rate or '暂无'} | 海报 {'有' if movie.cover else '无'}")

    failed = []
    if len(cities) < 300:
        failed.append("城市数量异常")
    if not movies:
        failed.append("热映列表为空")
    if not all(m.cover for m in movies):
        failed.append("存在缺少海报的条目")
    if not all(m.id for m in movies):
        failed.append("存在缺少 subject id 的条目")

    if failed:
        print("解析回归失败：" + "；".join(failed))
        return 1
    print("解析回归通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
