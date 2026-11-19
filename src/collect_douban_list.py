# -*- coding: utf-8 -*-
"""豆瓣列表普查器（rexxar 移动端 API）
通过 recommend 组合（标签×类型×地区）× 分页 + subject_collection 榜单，批量拉取豆瓣条目。
只落 douban_item 原始表，匹配融合由 match_douban.py 完成。
"""
import os, sys, json, time, argparse, re, itertools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import make_session, RateLimiter, get_conn_safe as get_conn, progress_set

BASE = "https://m.douban.com/rexxar/api/v2"
S = make_session(pool=4, retries=2)
LIMITER = RateLimiter(qps=1.6)
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})

MOVIE_TAGS = ["电影", "热门", "最新", "经典", "豆瓣高分", "冷门佳片", "奥斯卡", "院线", "华语", "欧美"]
TV_TAGS = ["热门", "美剧", "英剧", "韩剧", "日剧", "国产剧", "港剧", "日本动画", "综艺", "纪录片"]
GENRES = ["剧情", "喜剧", "动作", "爱情", "科幻", "动画", "悬疑", "惊悚", "恐怖", "纪录片",
          "短片", "家庭", "儿童", "传记", "历史", "战争", "犯罪", "奇幻", "冒险", "灾难", "武侠", "古装", "运动", "音乐", "歌舞"]
REGIONS = ["华语", "欧美", "韩国", "日本", "中国大陆", "美国", "中国香港", "中国台湾", "法国", "英国", "印度", "泰国"]
COLLECTIONS = ["movie_top250", "movie_showing", "movie_coming_soon", "tv_hot", "tv_airing",
               "tv_domestic", "tv_american", "tv_japanese", "tv_korean", "tv_animation",
               "tv_variety_show", "tv_documentary", "movie_real_time_hotest",
               "movie_weekly_best", "movie_score_9", "movie_new", "tv_score_9"]

def api(path, retry=3):
    import urllib.parse
    for i in range(retry):
        LIMITER.wait()
        try:
            r = S.get(BASE + path, timeout=30)
            if r.status_code == 200:
                try: return r.json()
                except Exception: return None
            if r.status_code == 404: return None
            if r.status_code in (403, 429):
                time.sleep(10 + i * 10); continue
            time.sleep(2 * (i + 1))
        except Exception:
            time.sleep(2 + i * 2)
    return None

def ensure_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS douban_item(
        douban_id TEXT PRIMARY KEY,
        type TEXT,
        title TEXT,
        card_subtitle TEXT,
        year INTEGER,
        countries TEXT,
        genres TEXT,
        directors TEXT,
        actors TEXT,
        rating REAL,
        votes INTEGER,
        tags TEXT,
        honors TEXT,
        pic TEXT,
        source_list TEXT,
        matched_title_id INTEGER,
        updated_at TEXT
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_douban_item_title ON douban_item(title)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_douban_item_matched ON douban_item(matched_title_id)")
    conn.commit()

def parse_card(card):
    """card_subtitle 形如 '2018 / 中国大陆 / 剧情 喜剧 / 文牧野 / 徐峥 王传君'"""
    parts = [p.strip() for p in (card or "").split("/")]
    year = None; countries = ""; genres = ""; directors = ""; actors = ""
    if parts:
        m = re.match(r"(\d{4})", parts[0])
        if m: year = int(m.group(1))
    idx = 1
    if len(parts) > idx and re.search(r"[\u4e00-\u9fa5]|美|韩|日|英|法|印", parts[idx] or ""):
        countries = parts[idx]; idx += 1
    if len(parts) > idx:
        genres = parts[idx]; idx += 1
    if len(parts) > idx:
        directors = parts[idx]; idx += 1
    if len(parts) > idx:
        actors = parts[idx]; idx += 1
    return year, countries, genres, directors, actors

JSONL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "douban_items.jsonl")

def save_items(conn, items, source_list, default_type=None):
    n = 0
    with open(JSONL_PATH, "a", encoding="utf-8") as f:
        for it in items or []:
            did = str(it.get("id") or "")
            if not did: continue
            title = it.get("title") or ""
            if not title: continue
            card = it.get("card_subtitle") or ""
            year, countries, genres, directors, actors = parse_card(card)
            rt = it.get("rating") or {}
            rec = {
                "douban_id": did,
                "type": it.get("type") or default_type or "",
                "title": title,
                "card_subtitle": card,
                "year": year, "countries": countries, "genres": genres,
                "directors": directors, "actors": actors,
                "rating": (rt.get("value") if isinstance(rt, dict) else None),
                "votes": (rt.get("count") if isinstance(rt, dict) else None),
                "tags": [t for t in (it.get("tags") or []) if isinstance(t, str)],
                "honors": [h.get("title", "") for h in (it.get("honor_infos") or []) if isinstance(h, dict)],
                "pic": (it.get("pic") or {}).get("large") if isinstance(it.get("pic"), dict) else None,
                "source_list": source_list,
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    return n

def run_lists(conn):
    ensure_table(conn)
    import urllib.parse
    total_new = 0; req = 0
    # 1) recommend 组合
    for kind, tags_list in (("movie", MOVIE_TAGS), ("tv", TV_TAGS)):
        combos = [({}, t) for t in tags_list]
        for g in GENRES:
            combos.append(({"类型": g}, kind if kind == "movie" else "热门"))
        for r in REGIONS:
            combos.append(({"地区": r}, kind if kind == "movie" else "热门"))
        for cats, tg in combos:
            if not tg: continue
            cat_s = urllib.parse.quote(json.dumps(cats, ensure_ascii=False)) if cats else "%7B%7D"
            for start in range(0, 500, 50):
                path = (f"/{kind}/recommend?refresh=0&start={start}&count=50"
                        f"&selected_categories={cat_s}&uncollect=false&tags={urllib.parse.quote(tg)}")
                d = api(path); req += 1
                if not d: break
                items = d.get("items") or []
                if not items: break
                n = save_items(conn, items, f"rec:{kind}:{tg}:{json.dumps(cats,ensure_ascii=False)}", kind)
                total_new += n
                print(f"  [list] {kind} tags={tg} cats={cats} start={start} items={len(items)} saved={n}", flush=True)
                if len(items) < 50: break
            print(f"  [req] {req} total={total_new}", flush=True)
    # 2) 榜单集合
    for c in COLLECTIONS:
        for start in range(0, 500, 50):
            d = api(f"/subject_collection/{c}/items?start={start}&count=50"); req += 1
            if not d: break
            items = d.get("subject_collection_items") or []
            if not items: break
            n = save_items(conn, items, f"coll:{c}")
            total_new += n
            print(f"  [coll] {c} start={start} items={len(items)} saved={n}", flush=True)
            if len(items) < 50: break
    print("[douban-list] req=", req, "items=", total_new, flush=True)
    print("[douban-list] DONE req=", req, flush=True)

if __name__ == "__main__":
    conn = get_conn()
    run_lists(conn)
    conn.close()
