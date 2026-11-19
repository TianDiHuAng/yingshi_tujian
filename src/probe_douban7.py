import requests, time, json
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})
u = "https://m.douban.com/rexxar/api/v2/movie/recommend?refresh=0&start=150&count=50&selected_categories=%7B%7D&uncollect=false&tags=%E7%94%B5%E5%BD%B1"
for i in range(4):
    t0 = time.time()
    try:
        r = S.get(u, timeout=60)
        print(i, "status", r.status_code, "len", len(r.text), "cost", round(time.time() - t0, 1))
        if r.status_code != 200:
            print("   body", r.text[:150])
    except Exception as e:
        print(i, "FAIL", str(e)[:120], round(time.time() - t0, 1))
    time.sleep(2)
