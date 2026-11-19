import requests, json, urllib.parse, time
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/", "Accept": "application/json"})
B = "https://m.douban.com/rexxar/api/v2"

def probe(p, label):
    try:
        r = S.get(B + p, timeout=25)
        if r.status_code != 200:
            print(label, "status", r.status_code); return
        j = r.json()
        items = j.get("items") or j.get("subjects") or []
        ids = [str(i.get("id")) for i in items[:5]]
        total = j.get("total") or j.get("total_count")
        print(f"{label:28s} n={len(items)} total={total} ids={ids[:3]}")
        return items
    except Exception as e:
        print(label, "FAIL", str(e)[:70])

# 1) tags 是否区分
for tg in ["喜剧", "恐怖", "纪录片", "动画", "2024", "华语"]:
    probe(f"/movie/tag?tags={urllib.parse.quote(tg)}&start=0&count=20", f"tag={tg}")
    time.sleep(1)
# 2) 分页深度
for st in [0, 200, 500, 1000, 2000, 5000]:
    probe(f"/movie/tag?tags=%E7%94%B5%E5%BD%B1&start={st}&count=20", f"movie/page start={st}")
    time.sleep(1)
# 3) count 上限
for c in [50, 100]:
    probe(f"/movie/tag?tags=%E7%94%B5%E5%BD%B1&start=0&count={c}", f"count={c}")
    time.sleep(1)
# 4) tv/tag
probe("/tv/tag?tags=%E5%9B%BD%E4%BA%A7%E5%89%A7&start=0&count=20", "tv/tag 国产剧")
time.sleep(1)
probe("/tv/tag?tags=%E7%BE%8E%E5%89%A7&start=0&count=20", "tv/tag 美剧")
