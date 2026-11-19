import requests, json, time, re
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://movie.douban.com/",
})

def t(name, url, **kw):
    try:
        r = S.get(url, timeout=25, **kw)
        print(f"[{name}] {r.status_code} len={len(r.text)} :: {r.text[:220].replace(chr(10),' ')}")
        return r
    except Exception as e:
        print(f"[{name}] FAIL {str(e)[:120]}")
        return None

t("suggest", "https://movie.douban.com/j/subject_suggest?q=%E7%BA%A2%E6%A5%BC%E6%A2%A6")
time.sleep(1.5)
r = t("suggest-en", "https://movie.douban.com/j/subject_suggest?q=Inception")
time.sleep(1.5)
if r and r.text.startswith("["):
    d = r.json()
    if d:
        sid = d[0].get("id")
        time.sleep(1.5)
        t("page", f"https://movie.douban.com/subject/{sid}/")
        time.sleep(1.5)
        t("rexxar", f"https://m.douban.com/rexxar/api/v2/movie/{sid}")
        time.sleep(1.5)
        t("chart", "https://movie.douban.com/j/chart/top_list?type=11&interval_id=100:90&action=&start=0&limit=20")
        time.sleep(1.5)
        t("newsearch", "https://movie.douban.com/j/new_search_subjects?sort=S&range=0,10&tags=%E7%94%B5%E5%BD%B1&start=0")
