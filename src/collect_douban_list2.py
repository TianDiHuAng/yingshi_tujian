# -*- coding: utf-8 -*-
"""豆瓣标签全量枚举采集（第二轮，扩大覆盖面）
用 tags 维度（类型/地区/年代/剧种）全量翻页，每标签最多 500 条，落 JSONL。
"""
import os, sys, json, time, random, urllib.parse
import requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

BASE = "https://m.douban.com/rexxar/api/v2"
OUT = os.path.join(ROOT, "data", "douban_items2.jsonl")
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})

MOVIE_TAGS = ["电影", "热门", "最新", "经典", "豆瓣高分", "冷门佳片", "奥斯卡", "院线", "华语", "欧美",
              "剧情", "喜剧", "动作", "爱情", "科幻", "动画", "悬疑", "惊悚", "恐怖", "纪录片",
              "短片", "情色", "音乐", "歌舞", "家庭", "儿童", "传记", "历史", "战争", "犯罪",
              "西部", "奇幻", "冒险", "灾难", "武侠", "古装", "运动", "黑色电影", "同性", "真人秀",
              "中国大陆", "美国", "中国香港", "中国台湾", "日本", "韩国", "英国", "法国", "德国",
              "意大利", "西班牙", "印度", "泰国", "俄罗斯", "加拿大", "澳大利亚", "巴西", "瑞典",
              "2026", "2025", "2024", "2023", "2022", "2021", "2020", "2019", "2018", "2017",
              "2016", "2015", "2014", "2013", "2012", "2010年代", "2000年代", "90年代", "80年代", "更早"]

TV_TAGS = ["热门", "国产剧", "美剧", "英剧", "韩剧", "日剧", "港剧", "台剧", "泰国剧", "日本动画",
           "欧美动画", "国产动画", "综艺", "纪录片", "剧情", "喜剧", "爱情", "悬疑", "惊悚", "科幻",
           "犯罪", "古装", "武侠", "家庭", "历史", "战争", "奇幻", "冒险", "真人秀", "脱口秀",
           "2026", "2025", "2024", "2023", "2022", "2021", "2020", "2019", "2018", "2017", "2016"]

def api(path, retry=3):
    for i in range(retry):
        try:
            r = S.get(BASE + path, timeout=30)
            if r.status_code == 200:
                try: return r.json()
                except Exception: return None
            if r.status_code == 404: return None
            if r.status_code in (403, 429):
                time.sleep(8 + i * 8); continue
            time.sleep(2 * (i + 1))
        except Exception:
            time.sleep(2 + i * 2)
    return None

def main():
    seen = set()
    if os.path.exists(OUT):
        for line in open(OUT, encoding="utf-8"):
            try: seen.add(json.loads(line)["douban_id"])
            except Exception: pass
    print("[list2] preloaded", len(seen), flush=True)
    f = open(OUT, "a", encoding="utf-8")
    added = 0; req = 0
    for kind, tags in (("movie", MOVIE_TAGS), ("tv", TV_TAGS)):
        for tg in tags:
            got = 0
            for start in range(0, 500, 50):
                path = (f"/{kind}/recommend?refresh={random.randint(0,2)}&start={start}&count=50"
                        f"&selected_categories=%7B%7D&uncollect=false&tags={urllib.parse.quote(tg)}")
                d = api(path); req += 1
                if not d: break
                items = d.get("items") or []
                if not items: break
                for it in items:
                    did = str(it.get("id") or "")
                    if not did or did in seen: continue
                    seen.add(did)
                    card = it.get("card_subtitle") or ""
                    rt = it.get("rating") or {}
                    pics = it.get("pic") or {}
                    rec = {
                        "douban_id": did, "type": it.get("type") or kind,
                        "title": it.get("title") or "", "card_subtitle": card,
                        "rating": (rt.get("value") if isinstance(rt, dict) else None),
                        "votes": (rt.get("count") if isinstance(rt, dict) else None),
                        "tags": [t for t in (it.get("tags") or []) if isinstance(t, str)],
                        "honors": [h.get("title", "") for h in (it.get("honor_infos") or []) if isinstance(h, dict)],
                        "pic": (pics.get("large") if isinstance(pics, dict) else None),
                        "source_list": f"tag:{kind}:{tg}",
                    }
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    added += 1; got += 1
                f.flush()
                if len(items) < 50: break
            print(f"  [tag] {kind}/{tg} new={got} total={added} req={req}", flush=True)
    f.close()
    print(f"[list2] DONE unique={len(seen)} added={added} req={req}", flush=True)

if __name__ == "__main__":
    main()
