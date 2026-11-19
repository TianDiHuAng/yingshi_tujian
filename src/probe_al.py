import requests, json, time
S = requests.Session()
Q = """
query($id:Int,$perPage:Int){
  Page(page:1, perPage:$perPage){
    media(type:ANIME, sort:ID, id_greater:$id){
      id title{romaji native} startDate{year}
    }
  }
}
"""
for cur in [7528, 8000, 20000, 100000]:
    for attempt in range(3):
        try:
            r = S.post("https://graphql.anilist.co", json={"query": Q, "variables": {"id": cur, "perPage": 50}}, timeout=40)
            d = r.json()
            m = ((d.get("data") or {}).get("Page") or {}).get("media")
            print(cur, r.status_code, "n=", len(m) if m else 0, (m[0]["id"] if m else None), (m[-1]["id"] if m else None), str(d.get("errors"))[:100] if d.get("errors") else "")
            break
        except Exception as e:
            print(cur, "err", str(e)[:80]); time.sleep(3)
    time.sleep(1.5)

# 同时查 total
Q2 = "query{Page(page:1,perPage:1){pageInfo{total currentPage lastPage}}}"
r = S.post("https://graphql.anilist.co", json={"query": Q2}, timeout=30)
print("pageinfo", r.text[:300])

# 试 Media 直查大 ID
Q3 = "query($id:Int){Media(id:$id){id title{romaji}}}"
for mid in [20000, 170000, 180000]:
    r = S.post("https://graphql.anilist.co", json={"query": Q3, "variables": {"id": mid}}, timeout=30)
    print("media", mid, r.text[:150])
