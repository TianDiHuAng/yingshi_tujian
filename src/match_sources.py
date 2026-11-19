# -*- coding: utf-8 -*-
"""跨源匹配与融合
1) Bangumi / AniList -> titles 关联（ID 优先，标题+年份兜底）
2) 未匹配的独有作品入库（扩展覆盖）
3) 回填评分/标签/声优/制作组/关联/多源ID
"""
import os, sys, json, re, time, argparse, unicodedata, sqlite3
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import get_conn_safe as get_conn

LOCK_TABLES = ["title_sources", "title_ratings", "title_tags", "voice_credits",
               "title_crew_ext", "title_studios", "title_relations", "title_ext"]

def norm(s):
    if not s: return ""
    s = unicodedata.normalize("NFKC", str(s)).lower()
    s = re.sub(r"[^\w\u3040-\u30ff\u4e00-\u9fff]+", "", s)
    return s

def strip_brackets(s):
    if not s: return ""
    s2 = re.sub(r"[\(（\[【][^\)）\]】]*[\)）\]】]", "", s)
    return s2.strip()

def build_title_index(conn):
    """title 规范化 -> [(title_id, year, media_type)]"""
    idx = defaultdict(list)
    cur = conn.cursor()
    for tid, title, en, jp, orig, year, mt in cur.execute(
            "select id,title,english_title,title_jp,original_title,year,media_type from titles"):
        for nm in (title, en, jp, orig):
            if not nm: continue
            for cand in (nm, strip_brackets(nm)):
                k = norm(cand)
                if k and len(k) >= 2:
                    idx[k].append((tid, year, mt))
    print(f"[idx] keys={len(idx)}", flush=True)
    return idx

def pick(idx, names, year, prefer_mt=None):
    cands = []
    for nm in names:
        if not nm: continue
        for c in (nm, strip_brackets(nm)):
            k = norm(c)
            if not k: continue
            cands.extend(idx.get(k, []))
    if not cands:
        return None, 0.0
    uniq = {}
    for tid, ty, mt in cands:
        if prefer_mt and mt and mt != prefer_mt:
            score = 0.5
        else:
            score = 0.8
        if year and ty:
            d = abs(int(ty) - int(year))
            if d == 0: score += 0.2
            elif d <= 1: score += 0.1
            elif d > 5: score -= 0.3
        elif year is None and ty is None:
            score -= 0.1
        uniq[tid] = max(uniq.get(tid, 0), score)
    if not uniq:
        return None, 0.0
    best = max(uniq.items(), key=lambda x: x[1])
    return best[0], best[1]

def ensure_source(conn, tid, source, sid, url, mtype="auto", conf=1.0):
    conn.execute("INSERT OR IGNORE INTO title_sources(title_id,source,source_id,url,match_type,confidence) "
                 "VALUES(?,?,?,?,?,?)", (tid, source, str(sid), url, mtype, conf))

def add_rating(conn, tid, source, score, scale, votes=None, rank=None, url=None):
    if score is None: return
    try: s10 = round(float(score) / float(scale) * 10, 2)
    except Exception: return
    conn.execute("INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,url,updated_at) "
                 "VALUES(?,?,?,?,?,?,?,?,datetime('now','localtime')) "
                 "ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score,raw_score=excluded.raw_score,"
                 "scale=excluded.scale,vote_count=excluded.vote_count,rank_no=excluded.rank_no,updated_at=datetime('now','localtime')",
                 (tid, source, s10, float(score), float(scale), votes, rank, url))

# ---------------- Bangumi -> titles ----------------
def match_bangumi(conn, create_new=True, min_conf=0.8):
    cur = conn.cursor()
    idx = build_title_index(conn)
    rows = cur.execute("select bgm_id,name,name_cn,date,platform,rating,rank_no,votes,summary,images,"
                       "tags_json,infobox_json,eps,total_eps,collection_done from bangumi_item where title_id is null").fetchall()
    print(f"[bgm] pending match={len(rows)}", flush=True)
    matched = created = 0
    for (bid, name, name_cn, date, platform, rating, rank_no, votes, summary, images,
         tags_json, infobox_json, eps, total_eps, coll) in rows:
        year = int(date[:4]) if date and date[:4].isdigit() else None
        mt = "movie" if platform in ("剧场版", "电影") else "tv"
        tid, conf = pick(idx, [name_cn, name], year, prefer_mt=mt)
        if tid and conf >= min_conf:
            matched += 1
        elif create_new:
            created += 1
            imgs = {}
            try: imgs = json.loads(images or "{}")
            except Exception: pass
            poster = imgs.get("large") or imgs.get("common") or imgs.get("medium") or ""
            cur.execute(
                "INSERT INTO titles(tmdb_id,media_type,category,title,original_title,title_en,title_jp,year,"
                "release_date,origin_country,country_name,overview,poster_path,vote_average,vote_count,popularity,"
                "status,season_count,episode_count,is_anime,tags,bangumi_id,bangumi_score,bangumi_rank,"
                "detail_fetched,sources,source_count) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (None, mt, "动漫动画", name_cn or name, name, None, name, year, date,
                 "JP", "日本", summary, poster, rating, votes, coll,
                 "Released", 1, eps or total_eps, 1, "", bid, rating, rank_no, 2, "bangumi", 1))
            tid = cur.lastrowid
            idx[norm(name_cn or name)].append((tid, year, mt))
        else:
            continue
        # 写关联
        cur.execute("update bangumi_item set title_id=? where bgm_id=?", (tid, bid))
        ensure_source(conn, tid, "bangumi", bid, f"https://bgm.tv/subject/{bid}", "title_year", conf)
        add_rating(conn, tid, "bangumi", rating, 10, votes, rank_no, f"https://bgm.tv/subject/{bid}")
        cur.execute("update titles set bangumi_id=?, bangumi_score=?, bangumi_rank=?, "
                    "poster_path=CASE WHEN poster_path IS NULL OR poster_path='' THEN ? ELSE poster_path END, "
                    "overview=CASE WHEN overview IS NULL OR overview='' THEN ? ELSE overview END, "
                    "episode_count=CASE WHEN episode_count IS NULL THEN ? ELSE episode_count END "
                    "where id=?", (bid, rating, rank_no, None, summary, eps or total_eps, tid))
        try: tags = json.loads(tags_json or "[]")
        except Exception: tags = []
        for t in tags[:40]:
            if t.get("name"):
                cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)",
                            (tid, t["name"], "bangumi", t.get("count") or 0))
        try: box = json.loads(infobox_json or "[]")
        except Exception: box = []
        for it in box:
            k = it.get("key"); v = it.get("value")
            if isinstance(v, list):
                v = " / ".join(str(x.get("v")) for x in v if isinstance(x, dict) and x.get("v"))
            if k and v:
                cur.execute("INSERT OR IGNORE INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)", (tid, k, str(v), "bangumi"))
                if k in ("动画制作", "製作", "制作", "配給"):
                    cur.execute("INSERT OR IGNORE INTO title_studios(title_id,source,name,role) VALUES(?,?,?,?)",
                                (tid, "bangumi", str(v), "production"))
                    cur.execute("update titles set studio_main=COALESCE(studio_main,?) where id=?", (str(v), tid))
        if matched + created and (matched + created) % 2000 == 0:
            conn.commit()
            print(f"  [bgm] matched={matched} created={created}", flush=True)
    conn.commit()
    print(f"[bgm] DONE matched={matched} created={created}", flush=True)

# ---------------- AniList -> titles ----------------
def match_anilist(conn, create_new=True, min_conf=0.8):
    cur = conn.cursor()
    # 先建立 外部ID -> title 映射
    ext_index = defaultdict(list)
    for row in cur.execute("select title_id, source, source_id from title_sources"):
        ext_index[(row[1], str(row[2]))].append(row[0])
    for row in cur.execute("select id, dna from (select id, null as dna from titles where 0)"):
        pass
    imdb_map = {r[1]: r[0] for r in cur.execute("select id, imdb_id from titles where imdb_id is not null")}
    mal_map = {}
    bgm_map = {str(r[1]): r[0] for r in cur.execute("select id, bangumi_id from titles where bangumi_id is not null")}
    idx = build_title_index(conn)
    rows = cur.execute("select anilist_id,id_mal,title_romaji,title_english,title_native,synonyms,format,"
                       "start_date,episodes,average_score,popularity,genres,tags_json,studios_json,staff_json,"
                       "external_json,relations_json,description,cover,country,season_year from anilist_item where title_id is null").fetchall()
    print(f"[anilist] pending match={len(rows)}", flush=True)
    matched = created = 0
    for (aid, idmal, romaji, eng, native, syns, fmt, start_date, eps, score, pop, genres,
         tags_json, studios_json, staff_json, external_json, relations_json, desc, cover, country, syear) in rows:
        year = int(start_date[:4]) if start_date and start_date[:4].isdigit() else syear
        # 1) 外部ID精确匹配
        tid = None; conf = 1.0
        try: ext = json.loads(external_json or "[]")
        except Exception: ext = []
        for e in ext:
            site = (e.get("site") or "").lower()
            url = e.get("url") or ""
            if site in ("imdb", "tmdb", "bangumi", "douban"):
                m = re.search(r"(tt\d{5,})", url)
                if site == "imdb" and m and m.group(1) in imdb_map:
                    tid = imdb_map[m.group(1)]; break
                m2 = re.search(r"(subject/\d+|/anime/\d+)", url)
                if site == "bangumi" and m2:
                    key = re.sub(r"\D", "", m2.group(1))
                    if key in bgm_map:
                        tid = bgm_map[key]; break
        if not tid and idmal:
            tid = mal_map.get(str(idmal))
        if not tid:
            tid, conf = pick(idx, [native, romaji, eng] + (syns or "").split(" | "), year,
                             prefer_mt="movie" if fmt in ("MOVIE",) else "tv")
        if tid and conf >= min_conf:
            matched += 1
        elif create_new:
            created += 1
            cur.execute(
                "INSERT INTO titles(tmdb_id,media_type,category,title,original_title,title_en,title_jp,year,"
                "release_date,origin_country,country_name,overview,poster_path,vote_average,vote_count,popularity,"
                "status,season_count,episode_count,is_anime,tags,anilist_id,anilist_score,detail_fetched,sources,source_count) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (None, "movie" if fmt == "MOVIE" else "tv", "动漫动画", native or romaji or eng, romaji,
                 eng, native, year, start_date, (country or "JP"), None, desc, cover,
                 round((score or 0) / 10.0, 2), None, pop, "Released", 1, eps, 1, "", aid,
                 round((score or 0) / 10.0, 2), 2, "anilist", 1))
            tid = cur.lastrowid
            if native or romaji:
                idx[norm(native or romaji)].append((tid, year, "tv"))
        else:
            continue
        cur.execute("update anilist_item set title_id=? where anilist_id=?", (tid, aid))
        ensure_source(conn, tid, "anilist", aid, f"https://anilist.co/anime/{aid}", "auto", conf)
        add_rating(conn, tid, "anilist", score, 100, None, None, f"https://anilist.co/anime/{aid}")
        cur.execute("update titles set anilist_id=?, anilist_score=?, "
                    "poster_path=CASE WHEN poster_path IS NULL OR poster_path='' THEN ? ELSE poster_path END, "
                    "overview=CASE WHEN overview IS NULL OR overview='' THEN ? ELSE overview END where id=?",
                    (aid, round((score or 0) / 10.0, 2), cover, desc, tid))
        for g in (genres or "").split(" | "):
            if g:
                cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)", (tid, g, "anilist", 0))
        try: tags = json.loads(tags_json or "[]")
        except Exception: tags = []
        for t in tags[:30]:
            if t.get("name"):
                cur.execute("INSERT OR IGNORE INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,?)",
                            (tid, t["name"], "anilist", t.get("rank") or 0))
        try: studios = json.loads(studios_json or "[]")
        except Exception: studios = []
        for s in studios:
            if s.get("name"):
                cur.execute("INSERT OR IGNORE INTO title_studios(title_id,source,studio_id,name,role) VALUES(?,?,?,?,?)",
                            (tid, "anilist", str(s.get("id")), s["name"], "main" if s.get("main") else "animation"))
                if s.get("main"):
                    cur.execute("update titles set studio_main=COALESCE(studio_main,?) where id=?", (s["name"], tid))
        try: staff = json.loads(staff_json or "[]")
        except Exception: staff = []
        for p in staff[:25]:
            if not p.get("name"): continue
            role = p.get("role") or ""
            if any(k in role for k in ("Japanese", "Chinese", "Korean", "English", "Chinese (Cantonese)")) \
               or "Voice" in role or "CV" in role:
                lang = "ja" if "Japanese" in role else ("zh" if "Chinese" in role else
                        ("en" if "English" in role else "ko" if "Korean" in role else ""))
                cur.execute("INSERT OR IGNORE INTO voice_credits(title_id,source,character,person_name,language,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", (tid, "anilist", role.split(" (")[0], p["name"], lang, str(p.get("id"))))
            else:
                cur.execute("INSERT OR IGNORE INTO title_crew_ext(title_id,source,department,job,person_name,source_person_id) "
                            "VALUES(?,?,?,?,?,?)", (tid, "anilist", "production", role, p["name"], str(p.get("id"))))
        try: rels = json.loads(relations_json or "[]")
        except Exception: rels = []
        RM = {"PREQUEL": "prequel", "SEQUEL": "sequel", "SIDE_STORY": "side_story",
              "PARENT": "main", "SPIN_OFF": "spin_off", "ALTERNATIVE": "alternative"}
        for r in rels:
            cur.execute("INSERT INTO title_relations(title_id,relation_type,related_source,related_id,related_title,related_year) "
                        "VALUES(?,?,?,?,?,?)",
                        (tid, RM.get(r.get("rel"), str(r.get("rel") or "").lower()), "anilist",
                         str(r.get("id")), r.get("title"), r.get("year")))
        if matched + created and (matched + created) % 2000 == 0:
            conn.commit()
            print(f"  [anilist] matched={matched} created={created}", flush=True)
    conn.commit()
    print(f"[anilist] DONE matched={matched} created={created}", flush=True)

def refresh_sources(conn):
    """刷新 titles.sources / source_count / 综合评分"""
    cur = conn.cursor()
    cur.execute("""
        UPDATE titles SET
          sources = (SELECT group_concat(source, ',') FROM (SELECT DISTINCT source FROM title_ratings WHERE title_id = titles.id)),
          source_count = (SELECT count(DISTINCT source) FROM title_ratings WHERE title_id = titles.id)
    """)
    # 综合分：多源加权均值
    cur.execute("""
        UPDATE titles SET vote_average = (
            SELECT ROUND(AVG(score), 2) FROM title_ratings WHERE title_id = titles.id AND score IS NOT NULL
        ) WHERE id IN (SELECT DISTINCT title_id FROM title_ratings)
    """)
    conn.commit()
    print("[refresh] done", flush=True)

def rel_link(conn):
    """把 title_relations 中能映射到库内作品的回填 related_title_id"""
    cur = conn.cursor()
    cur.execute("""
        UPDATE title_relations SET related_title_id = (
            SELECT ts.title_id FROM title_sources ts
            WHERE ts.source = title_relations.related_source
              AND ts.source_id = title_relations.related_id LIMIT 1
        ) WHERE related_title_id IS NULL
    """)
    conn.commit()
    print("[rel_link]", cur.rowcount, flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all")
    a = ap.parse_args()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("CREATE INDEX IF NOT EXISTS idx_titles_year ON titles(year)")
    conn.commit()
    if a.stage in ("all", "bangumi"):
        match_bangumi(conn)
    if a.stage in ("all", "anilist"):
        match_anilist(conn)
    if a.stage in ("all", "rel"):
        rel_link(conn)
    refresh_sources(conn)
    for q, lab in [("select count(*) from titles", "titles"),
                   ("select count(*) from title_sources", "sources"),
                   ("select count(*) from title_ratings", "ratings"),
                   ("select count(*) from voice_credits", "voice"),
                   ("select count(*) from title_studios", "studios"),
                   ("select count(*) from title_tags", "tags"),
                   ("select count(*) from title_relations", "relations")]:
        print(lab, cur.execute(q).fetchone()[0])
    conn.close()
