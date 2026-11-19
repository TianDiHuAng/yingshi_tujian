# -*- coding: utf-8 -*-
import requests, json, time
UA = {"User-Agent": "MovieEncyclopedia/1.0 (personal study project)"}
B = "https://api.bgm.tv"
for off in [0, 10000, 20000, 30000]:
    try:
        r = requests.get(f"{B}/v0/subjects", params={"type": 2, "limit": 1, "offset": off}, headers=UA, timeout=20)
        print("list offset", off, "->", r.status_code, r.text[:120].replace("\n", " "))
    except Exception as e:
        print("list offset", off, "ERR", type(e).__name__, e)
    time.sleep(0.4)
r = requests.get(f"{B}/v0/subjects/253/characters", headers=UA, timeout=20)
d = r.json()
print("\ncharacters:", r.status_code, "n=", len(d) if isinstance(d, list) else str(d)[:200])
if isinstance(d, list) and d:
    print(json.dumps(d[0], ensure_ascii=False)[:700])
r = requests.get(f"{B}/v0/subjects/253/persons", headers=UA, timeout=20)
d2 = r.json()
print("\npersons:", r.status_code, "n=", len(d2) if isinstance(d2, list) else str(d2)[:200])
if isinstance(d2, list) and d2:
    print(json.dumps(d2[0], ensure_ascii=False)[:400])
r = requests.get(f"{B}/v0/subjects/253/subjects", headers=UA, timeout=20)
print("\nrelated:", r.status_code, str(r.json())[:300])
r = requests.get(f"{B}/v0/subjects/253", headers=UA, timeout=20)
dd = r.json()
print("\ndetail keys:", list(dd.keys()))
print("tags:", json.dumps(dd.get("tags", [])[:5], ensure_ascii=False))
print("infobox:", json.dumps([i.get("key") for i in dd.get("infobox", [])], ensure_ascii=False))
