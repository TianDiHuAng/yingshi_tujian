import requests, json, urllib.parse, time
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/", "Accept": "application/json"})
B = "https://m.douban.com/rexxar/api/v2"
cat = urllib.parse.quote(json.dumps({"类型": "喜剧"}, ensure_ascii=False))
tests = [
    ("movie/tag", f"/movie/tag?tags=%E5%96%9C%E5%89%A7&start=0&count=20"),
    ("movie/tag2", f"/movie/tag?tags=%E7%94%B5%E5%BD%B1&start=0&count=20&sort=recommend"),
    ("rec_cat", f"/movie/recommend?refresh=0&start=0&count=50&selected_categories={cat}&uncollect=false&tags=%E7%94%B5%E5%BD%B1"),
    ("tv_tags", "/tv/recommend?refresh=0&start=0&count=50&selected_categories=%7B%7D&uncollect=false&tags=%E5%9B%BD%E4%BA%A7%E5%89%A7"),
    ("search", "/search/subjects?q=%E5%96%9C%E5%89%A7&type=movie&start=0&count=20"),
    ("coll_list", "/subject_collection?category=movie&start=0&count=20"),
]
for name, p in tests:
    try:
        r = S.get(B + p, timeout=25)
        j = None
        try: j = r.json()
        except Exception: pass
        n = 0; first = ""
        if isinstance(j, dict):
            for key in ("items", "subjects", "subject_collection_items", "subject_collections", "data"):
                if key in j and isinstance(j[key], list):
                    n = len(j[key])
                    if n: first = str(j[key][0])[:120]
                    break
        print(f"{name:12s} status={r.status_code} len={len(r.text)} n={n}")
        if n: print("   first:", first)
        elif r.status_code != 200: print("   body:", r.text[:120])
    except Exception as e:
        print(name, "FAIL", str(e)[:80])
    time.sleep(1.5)
