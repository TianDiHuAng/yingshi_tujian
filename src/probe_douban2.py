import requests, json, time, re, random
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://movie.douban.com/",
})
# 1) 先拿 cookie
for u in ["https://www.douban.com/", "https://movie.douban.com/"]:
    try:
        r = S.get(u, timeout=25)
        print("cookie-get", u, r.status_code, dict(S.cookies))
    except Exception as e:
        print("cookie fail", str(e)[:100])
    time.sleep(2)

def t(name, url, **kw):
    try:
        r = S.get(url, timeout=25, **kw)
        print(f"[{name}] {r.status_code} len={len(r.text)} :: {r.text[:200].replace(chr(10),' ')}")
        return r
    except Exception as e:
        print(f"[{name}] FAIL {str(e)[:120]}")
        return None

r = t("suggest", "https://movie.douban.com/j/subject_suggest?q=" + requests.utils.quote("红楼梦"))
time.sleep(2)
r2 = t("suggest2", "https://movie.douban.com/j/subject_suggest", params={"q": "霸王别姬"})
time.sleep(2)
t("movie-search-html", "https://movie.douban.com/subject_search?search_text=" + requests.utils.quote("霸王别姬"))
time.sleep(2)
t("rexxar-search", "https://m.douban.com/rexxar/api/v2/search?q=" + requests.utils.quote("霸王别姬") + "&type=movie&count=10&start=0",
  headers={"Referer": "https://m.douban.com/"})
