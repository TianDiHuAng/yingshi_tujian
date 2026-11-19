import requests, time, json, urllib.parse
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})
for typ in ["movie", "tv", ""]:
    q = urllib.parse.quote("霸王别姬" if typ != "tv" else "明星大侦探")
    u = f"https://m.douban.com/rexxar/api/v2/search?q={q}&count=6&start=0" + (f"&type={typ}" if typ else "")
    try:
        r = S.get(u, timeout=25)
        print(typ or "none", r.status_code, len(r.text), r.text[:180].replace("\n", " "))
        if r.status_code == 200:
            d = r.json()
            items = ((d.get("contents") or {}) or {}).get("items") or []
            print("   items", len(items), json.dumps(items[0], ensure_ascii=False)[:400] if items else "")
    except Exception as e:
        print(typ, "FAIL", str(e)[:120])
    time.sleep(3)

# 详情
for kind, did in [("movie", "1291546")]:
    u = f"https://m.douban.com/rexxar/api/v2/{kind}/{did}"
    r = S.get(u, timeout=25)
    print("detail", r.status_code, len(r.text))
    if r.status_code == 200:
        d = r.json()
        print("keys", list(d.keys())[:30])
        print("rating", d.get("rating"), "genres", d.get("genres"))
        print("aka", (d.get("aka") or [])[:4], "countries", d.get("countries"), "pubdate", d.get("pubdate"))
        print("directors", [(x.get("name"), x.get("id")) for x in (d.get("directors") or [])[:3]])
        print("actors", [(x.get("name"), x.get("id")) for x in (d.get("actors") or [])[:3]])
        print("imdb", d.get("imdb"), "durations", d.get("durations"), "intro", (d.get("intro") or "")[:60])
