import requests, time, json, urllib.parse
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})
def g(name, u, n=160):
    try:
        r = S.get(u, timeout=30)
        t = r.text
        print(f"[{name}] {r.status_code} len={len(t)} :: {t[:n]}")
        if r.status_code == 200:
            d = json.loads(t)
            print("   keys", list(d.keys())[:12])
            for k in ("total", "count", "start"):
                if k in d: print("   ", k, d[k])
            for key in ("items", "subject_collection_items"):
                if key in d and d[key]:
                    print("   n_items", len(d[key]), "first keys", list(d[key][0].keys())[:18])
            return d
    except Exception as e:
        print(f"[{name}] FAIL {str(e)[:100]}")
    return None

x = g("rec-movie", "https://m.douban.com/rexxar/api/v2/movie/recommend?refresh=0&start=0&count=50&selected_categories=%7B%7D&uncollect=false&tags=%E7%94%B5%E5%BD%B1")
time.sleep(3)
x = g("rec-movie-p2", "https://m.douban.com/rexxar/api/v2/movie/recommend?refresh=0&start=50&count=50&selected_categories=%7B%7D&uncollect=false&tags=%E7%94%B5%E5%BD%B1")
time.sleep(3)
x = g("rec-tv", "https://m.douban.com/rexxar/api/v2/tv/recommend?refresh=0&start=0&count=50&selected_categories=%7B%7D&uncollect=false&tags=%E7%83%AD%E9%97%A8")
time.sleep(3)
x = g("rec-movie-cat", "https://m.douban.com/rexxar/api/v2/movie/recommend?refresh=0&start=0&count=50&selected_categories=%7B%22%E7%B1%BB%E5%9E%8B%22%3A%22%E5%89%A7%E6%83%85%22%7D&uncollect=false&tags=%E7%94%B5%E5%BD%B1")
if x and x.get("items"):
    print("sample item:", json.dumps(x["items"][0], ensure_ascii=False)[:900])
