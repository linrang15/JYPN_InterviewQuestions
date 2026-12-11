import requests
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
     "Referer": "https://movie.douban.com/"}
for u in ["https://movie.douban.com/j/subject_suggest?q=%E9%98%BF%E8%8E%AB",
          "https://movie.douban.com/cinema/nowplaying/guangzhou/",
          "https://m.douban.com/rexxar/api/v2/movie/for_each_site?start=0&count=20"]:
    r = requests.get(u, headers=H, timeout=10)
    print(r.status_code, len(r.text), u)

"""
(base) ruanglin@ruanglin:~/JYPN_InterviewQuestions$ python 1.test_url.py 
200 2 https://movie.douban.com/j/subject_suggest?q=%E9%98%BF%E8%8E%AB
200 307651 https://movie.douban.com/cinema/nowplaying/guangzhou/
404 163 https://m.douban.com/rexxar/api/v2/movie/for_each_site?start=0&count=20

subject_suggest 返回 200 但长度只有 2，几乎可以肯定是 []（空数组两个字符）。接口是活的!只是“阿莫”这个词没匹配到片名。换成“阿甘”“流浪地球”“肖申克”再试一次，大概率就有数据了。
nowplaying/guangzhou 返回 200、307KB，这是最重要的一条链路，城市切换直接改 URL 里的城市拼音即可。
rexxar 的 for_each_site 已经 404，废弃。改用同族的 in_theaters / coming_soon。
"""
