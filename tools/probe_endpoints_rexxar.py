import requests

H = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

CASES = [
    ("suggest-阿甘",   "https://movie.douban.com/j/subject_suggest?q=%E9%98%BF%E7%94%98",
     {"Referer": "https://movie.douban.com/"}),
    ("suggest-流浪地球", "https://movie.douban.com/j/subject_suggest?q=%E6%B5%81%E6%B5%AA%E5%9C%B0%E7%90%83",
     {"Referer": "https://movie.douban.com/"}),
    ("rexxar-in_theaters", "https://m.douban.com/rexxar/api/v2/movie/in_theaters?start=0&count=20&for_mobile=1",
     {"Referer": "https://m.douban.com/movie/"}),
    ("rexxar-coming_soon", "https://m.douban.com/rexxar/api/v2/movie/coming_soon?start=0&count=20&for_mobile=1",
     {"Referer": "https://m.douban.com/movie/"}),
    ("rexxar-detail",  "https://m.douban.com/rexxar/api/v2/movie/26752082?for_mobile=1",
     {"Referer": "https://m.douban.com/movie/"}),
    ("search-html",    "https://search.douban.com/movie/subject_search?search_text=%E9%98%BF%E7%94%98&cat=1002", {}),
]

for name, url, extra in CASES:
    h = dict(H); h.update(extra)
    try:
        r = requests.get(url, headers=h, timeout=10)
        print(f"[{name}] {r.status_code} len={len(r.text)}")
        print("   ", r.text[:300].replace("\n", " "))
    except Exception as e:
        print(f"[{name}] EXC {e}")
