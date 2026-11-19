# -*- coding: utf-8 -*-
"""多源融合引擎：把 douban / imdb / bangumi / anilist / tvmaze 数据融合进 titles 主表
用法：python fusion.py --source douban|imdb|bangumi|anilist|tvmaze|report
幂等：可重复运行，已融合的跳过；未匹配的条目在满足质量门槛时新建 titles 记录扩充库容。
"""
import os, sys, json, re, time, argparse, unicodedata, sqlite3
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")

PUNC = re.compile(r"[\s\u3000·・:：,，.。!！?？;；'\"“”‘’()（）\[\]【】<>《》\-—_/\\|~～&＆+＋#＃@＊*]+")
CJK = re.compile(r"[\u4e00-\u9fff]")

def norm(s):
    if not s: return ""
    s = unicodedata.normalize("NFKC", str(s)).lower()
    s = PUNC.sub("", s)
    return s.strip()

ANIME_HINT = ("动画", "动漫", "アニメ", "anime", "动画片", "国漫", "日漫")

def get_conn():
    conn = sqlite3.connect(DB, timeout=180, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=180000")
    return conn

def retry(fn, n=8, wait=2.0):
    for i in range(n):
        try: return fn()
        except sqlite3.OperationalError as e:
            if "locked" in str(e) or "busy" in str(e):
                time.sleep(wait * (i + 1)); continue
            raise
    raise RuntimeError("db locked after retries")

def build_index(conn):
    """内存索引：norm_title -> [(id, year)]，以及 tmdb/imdb/douban 映射"""
    idx = {}
    maps = {"imdb_id": {}, "douban_id": {}, "bangumi_id": {}, "anilist_id": {}}
    cols = "id,tmdb_id,media_type,title,original_title,english_title,title_zh,year,imdb_id,douban_id,bangumi_id,anilist_id,category,is_anime,zb_aliases"
    cur = conn.execute(f"SELECT {cols} FROM titles")
    rows = cur.fetchall()
    for r in rows:
        (tid, tmdb_id, mt, t, orig, en, tzh, year, imdb_id, douban_id, bgm_id, al_id, cat, is_anime, aliases) = r
        for name in (t, orig, en, tzh):
            k = norm(name)
            if not k: continue
            idx.setdefault(k, []).append((tid, year))
        if aliases:
            for nm in re.split(r"[,|;；、]", str(aliases)):
                k = norm(nm)
                if k and len(k) >= 2:
                    idx.setdefault(k, []).append((tid, year))
        if imdb_id: maps["imdb_id"][str(imdb_id)] = tid
        if douban_id: maps["douban_id"][str(douban_id)] = tid
        if bgm_id: maps["bangumi_id"][str(bgm_id)] = tid
        if al_id: maps["anilist_id"][str(al_id)] = tid
    return idx, maps, len(rows)

def pick(cands, year, tol=1):
    """在候选里按年份挑最接近的"""
    if not cands: return None
    if year is None:
        return cands[0][0] if len(cands) == 1 else None
    best = None; bestd = 999
    for tid, y in cands:
        if y is None: continue
        d = abs(y - year)
        if d <= tol and d < bestd:
            best, bestd = tid, d
    return best

def add_rating(conn, tid, source, score, votes=None, rank=None, url=None, scale=10):
    if score is None: return
    try:
        score = float(score)
    except Exception:
        return
    if score <= 0: return
    retry(lambda: conn.execute(
        """INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,url,updated_at)
           VALUES(?,?,?,?,?,?,?,?,datetime('now','localtime'))
           ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score, raw_score=excluded.raw_score,
             vote_count=COALESCE(excluded.vote_count,vote_count), rank_no=COALESCE(excluded.rank_no,rank_no),
             url=COALESCE(excluded.url,url), updated_at=datetime('now','localtime')""",
        (tid, source, score, score, scale, votes, rank, url)))

def add_tags(conn, tid, tags, source):
    if not tags: return
    for tg in tags:
        tg = (tg or "").strip()
        if not tg or len(tg) > 30: continue
        retry(lambda: conn.execute(
            """INSERT INTO title_tags(title_id,tag,source,weight) VALUES(?,?,?,1)
               ON CONFLICT(title_id,tag) DO NOTHING""", (tid, tg, source)))

def add_source(conn, tid, source, sid, url=None, mt="auto", conf=1.0):
    retry(lambda: conn.execute(
        """INSERT INTO title_sources(title_id,source,source_id,url,match_type,confidence)
           VALUES(?,?,?,?,?,?) ON CONFLICT(source,source_id) DO NOTHING""",
        (tid, source, str(sid), url, mt, conf)))

def add_ext(conn, tid, k, v, source):
    if v in (None, "", 0): return
    retry(lambda: conn.execute(
        """INSERT INTO title_ext(title_id,k,v,source) VALUES(?,?,?,?)
           ON CONFLICT(title_id,k,source) DO UPDATE SET v=excluded.v""",
        (tid, k, str(v)[:500], source)))

def mark_sources(conn, tids):
    if not tids: return
    for tid in tids:
        retry(lambda: conn.execute(
            """UPDATE titles SET source_count=(SELECT count(DISTINCT source) FROM title_ratings WHERE title_id=?)
               WHERE id=?""", (tid, tid)))

ROLE_MAP = {"director": "导演", "actor": "演员", "actress": "演员", "writer": "编剧", "self": "本人",
            "producer": "制片", "composer": "作曲", "editor": "剪辑", "cinematographer": "摄影"}

def fusion_douban(conn, idx, maps, limit=0):
    cur = conn.execute("""SELECT douban_id,type,title,year,countries,genres,directors,actors,rating,votes,tags,honors,pic,source_list
                          FROM douban_item WHERE matched_title_id IS NULL AND title IS NOT NULL""")
    rows = cur.fetchall()
    print(f"[douban] pending = {len(rows)}", flush=True)
    hit = 0; new = 0; touched = []
    for i, r in enumerate(rows):
        (did, typ, title, year, countries, genres, directors, actors, rating, votes, tags, honors, pic, srcl) = r
        if limit and i >= limit: break
        k = norm(title)
        tid = maps["douban_id"].get(str(did))
        mtype = "exact" if tid else None
        if not tid:
            tid = pick(idx.get(k, []), year)
            mtype = "fuzzy" if tid else None
        if not tid:
            # 同标题不同年份：无年份时若唯一也接受
            c = idx.get(k, [])
            if len(c) == 1 and year is None:
                tid = c[0][0]; mtype = "title_only"
        if tid:
            hit += 1
            add_rating(conn, tid, "douban", rating, votes, url=f"https://movie.douban.com/subject/{did}/")
            taglist = [t for t in (tags or "").split(" | ") if t]
            if genres: taglist += [g.strip() for g in genres.split() if g.strip()]
            add_tags(conn, tid, taglist[:30], "douban")
            add_source(conn, tid, "douban", did, f"https://movie.douban.com/subject/{did}/", mtype)
            add_ext(conn, tid, "douban_director", directors, "douban")
            add_ext(conn, tid, "douban_actor", actors, "douban")
            retry(lambda: conn.execute(
                """UPDATE titles SET douban_id=COALESCE(douban_id,?), douban_score=COALESCE(?,douban_score),
                   douban_votes=COALESCE(?,douban_votes),
                   douban_url=COALESCE(douban_url,?) WHERE id=?""",
                (str(did), rating, votes, f"https://movie.douban.com/subject/{did}/", tid)))
            if directors:
                for nm in re.split(r"[/、,，\s]+", directors)[:3]:
                    if nm and len(nm) <= 20:
                        retry(lambda: conn.execute(
                            """INSERT INTO title_crew_ext(title_id,source,department,job,person_name)
                               VALUES(?,?,?,?,?) ON CONFLICT(title_id,source,job,person_name) DO NOTHING""",
                            (tid, "douban", "Directing", "导演", nm)))
            if actors:
                for nm in re.split(r"[/、,，\s]+", actors)[:8]:
                    if nm and len(nm) <= 20:
                        retry(lambda: conn.execute(
                            """INSERT INTO title_crew_ext(title_id,source,department,job,person_name)
                               VALUES(?,?,?,?,?) ON CONFLICT(title_id,source,job,person_name) DO NOTHING""",
                            (tid, "douban", "Acting", "演员", nm)))
            retry(lambda: conn.execute("UPDATE douban_item SET matched_title_id=? WHERE douban_id=?", (tid, did)))
            touched.append(tid)
        else:
            # 新建：有评分或有演员信息即入库
            if (rating is None and not actors and not directors) or not k:
                retry(lambda: conn.execute("UPDATE douban_item SET matched_title_id=-1 WHERE douban_id=?", (did,)))
                continue
            is_anime = 1 if any(h in (genres or "") + (tags or "") for h in ANIME_HINT) else 0
            cat = "动漫动画" if is_anime else ("电视剧" if typ in ("tv", "TV", "剧集") or "剧" in (typ or "") else "电影")
            mt = "tv" if cat in ("电视剧", "动漫动画") and typ in ("tv",) else "movie"
            ph = -int(re.sub(r"\D", "", str(did)) or 0) or -(10 ** 9 + i)
            try:
                retry(lambda: conn.execute(
                    """INSERT INTO titles(tmdb_id,media_type,category,title,original_title,year,country_name,
                         overview,poster_path,douban_id,douban_score,douban_votes,is_anime,detail_fetched,source_count,sources)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,1,'douban')""",
                    (ph, mt, cat, title, title, year, countries, None, pic, str(did), rating, votes, is_anime)))
            except sqlite3.IntegrityError:
                tid = conn.execute("SELECT id FROM titles WHERE tmdb_id=? AND media_type=?", (ph, mt)).fetchone()
                tid = tid[0] if tid else None
            else:
                tid = conn.execute("SELECT id FROM titles WHERE tmdb_id=? AND media_type=?", (ph, mt)).fetchone()
                tid = tid[0] if tid else None
            if not tid:
                retry(lambda: conn.execute("UPDATE douban_item SET matched_title_id=-1 WHERE douban_id=?", (did,)))
                continue
            new += 1
            idx.setdefault(k, []).append((tid, year))
            maps["douban_id"][str(did)] = tid
            add_rating(conn, tid, "douban", rating, votes, url=f"https://movie.douban.com/subject/{did}/")
            taglist = [t for t in (tags or "").split(" | ") if t]
            if genres: taglist += [g.strip() for g in genres.split() if g.strip()]
            add_tags(conn, tid, taglist[:30], "douban")
            add_source(conn, tid, "douban", did, f"https://movie.douban.com/subject/{did}/", "new")
            arr = [x for x in (json.loads(honors) if honors and honors.startswith("[") else [])] if honors else []
            retry(lambda: conn.execute("UPDATE douban_item SET matched_title_id=? WHERE douban_id=?", (tid, did)))
            touched.append(tid)
        if (i + 1) % 2000 == 0:
            print(f"  [douban] {i+1}/{len(rows)} hit={hit} new={new}", flush=True)
    mark_sources(conn, touched)
    print(f"[douban] DONE hit={hit} new={new}", flush=True)

def fusion_imdb(conn, idx, maps):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(imdb_title)")}
    print("[imdb] columns:", sorted(cols), flush=True)
    sel = "imdb_id,title,original_title,year,rating,votes,runtime,genres,is_series" if "is_series" in cols else "imdb_id,title,year,rating,votes,genres"
    try:
        rows = conn.execute(f"SELECT {sel} FROM imdb_title WHERE matched_title_id IS NULL").fetchall()
    except Exception as e:
        print("[imdb] select fail", e, flush=True); return
    print(f"[imdb] pending = {len(rows)}", flush=True)
    hit = 0; new = 0; touched = []
    for i, r in enumerate(rows):
        d = dict(zip(sel.split(","), r))
        iid = d.get("imdb_id")
        tid = maps["imdb_id"].get(str(iid))
        mtype = "exact" if tid else None
        year = d.get("year")
        if not tid:
            k = norm(d.get("title"))
            tid = pick(idx.get(k, []), year)
            if not tid and d.get("original_title"):
                tid = pick(idx.get(norm(d["original_title"]), []), year)
            mtype = "fuzzy" if tid else None
        if not tid: continue
        hit += 1
        add_rating(conn, tid, "imdb", d.get("rating"), d.get("votes"))
        if d.get("genres"): add_tags(conn, tid, str(d["genres"]).split(","), "imdb")
        add_source(conn, tid, "imdb", iid, f"https://www.imdb.com/title/{iid}/", mtype)
        retry(lambda: conn.execute(
            """UPDATE titles SET imdb_id=COALESCE(imdb_id,?), imdb_rating=COALESCE(?,imdb_rating),
               imdb_votes=COALESCE(?,imdb_votes) WHERE id=?""",
            (iid, d.get("rating"), d.get("votes"), tid)))
        retry(lambda: conn.execute("UPDATE imdb_title SET matched_title_id=? WHERE imdb_id=?", (tid, iid)))
        touched.append(tid)
        if (i + 1) % 5000 == 0: print(f"  [imdb] {i+1}/{len(rows)} hit={hit}", flush=True)
    mark_sources(conn, touched)
    print(f"[imdb] DONE hit={hit}", flush=True)

def fusion_bangumi(conn, idx, maps):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(bangumi_item)")}
    print("[bangumi] columns:", sorted(cols), flush=True)
    sel_cols = [c for c in ("bangumi_id","name","name_cn","year","score","rank","tags","summary","image") if c in cols]
    rows = conn.execute(f"SELECT {','.join(sel_cols)} FROM bangumi_item").fetchall()
    print(f"[bangumi] rows = {len(rows)}", flush=True)
    hit = 0; touched = []
    for i, r in enumerate(rows):
        d = dict(zip(sel_cols, r))
        bid = d.get("bangumi_id")
        tid = maps["bangumi_id"].get(str(bid))
        year = None
        try:
            if d.get("year"): year = int(str(d["year"])[:4])
        except Exception: pass
        if not tid:
            for nm in (d.get("name_cn"), d.get("name")):
                if not nm: continue
                tid = pick(idx.get(norm(nm), []), year)
                if tid: break
        if not tid: continue
        hit += 1
        add_rating(conn, tid, "bangumi", d.get("score"), rank=d.get("rank"))
        retry(lambda: conn.execute(
            """UPDATE titles SET bangumi_id=COALESCE(bangumi_id,?), bangumi_score=COALESCE(?,bangumi_score),
               bangumi_rank=COALESCE(?,bangumi_rank) WHERE id=?""",
            (bid, d.get("score"), d.get("rank"), tid)))
        add_source(conn, tid, "bangumi", bid, f"https://bgm.tv/subject/{bid}/")
        tags = d.get("tags")
        if tags:
            try:
                tl = json.loads(tags) if isinstance(tags, str) and tags.startswith("[") else [t for t in str(tags).split(",")]
                add_tags(conn, tid, [x if isinstance(x, str) else str(x) for x in tl][:30], "bangumi")
            except Exception: pass
        touched.append(tid)
        if (i + 1) % 5000 == 0: print(f"  [bangumi] {i+1}/{len(rows)} hit={hit}", flush=True)
    mark_sources(conn, touched)
    print(f"[bangumi] DONE hit={hit}", flush=True)

def fusion_anilist(conn, idx, maps):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(anilist_item)")}
    print("[anilist] columns:", sorted(cols), flush=True)
    sel_cols = [c for c in ("anilist_id","title_romaji","title_english","title_native","season_year","average_score",
                            "mean_score","popularity","genres","tags","studios","format") if c in cols]
    if "anilist_id" not in sel_cols:
        print("[anilist] no id col, skip", flush=True); return
    rows = conn.execute(f"SELECT {','.join(sel_cols)} FROM anilist_item").fetchall()
    print(f"[anilist] rows = {len(rows)}", flush=True)
    hit = 0; touched = []
    for i, r in enumerate(rows):
        d = dict(zip(sel_cols, r))
        aid = d.get("anilist_id")
        tid = maps["anilist_id"].get(str(aid))
        year = d.get("season_year")
        try: year = int(year) if year else None
        except Exception: year = None
        if not tid:
            for key in ("title_native", "title_english", "title_romaji"):
                nm = d.get(key)
                if not nm: continue
                tid = pick(idx.get(norm(nm), []), year)
                if tid: break
        if not tid: continue
        hit += 1
        sc = d.get("average_score") or d.get("mean_score")
        add_rating(conn, tid, "anilist", (sc / 10.0) if sc else None, d.get("popularity"))
        retry(lambda: conn.execute(
            """UPDATE titles SET anilist_id=COALESCE(anilist_id,?), anilist_score=COALESCE(?,anilist_score),
               title_jp=COALESCE(title_jp,?) WHERE id=?""",
            (aid, sc, d.get("title_native"), tid)))
        add_source(conn, tid, "anilist", aid, f"https://anilist.co/anime/{aid}/")
        g = d.get("genres")
        if g:
            try:
                tl = json.loads(g) if isinstance(g, str) and g.startswith("[") else [g]
                add_tags(conn, tid, [str(x) for x in tl][:20], "anilist")
            except Exception: pass
        touched.append(tid)
        if (i + 1) % 5000 == 0: print(f"  [anilist] {i+1}/{len(rows)} hit={hit}", flush=True)
    mark_sources(conn, touched)
    print(f"[anilist] DONE hit={hit}", flush=True)

def fusion_tvmaze(conn, idx, maps):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tvmaze_show)")}
    print("[tvmaze] columns:", sorted(cols), flush=True)
    idc = "show_id" if "show_id" in cols else ("tvmaze_id" if "tvmaze_id" in cols else None)
    if not idc:
        print("[tvmaze] no id col", flush=True); return
    sel_cols = [c for c in (idc, "name", "premiered", "rating", "genres", "summary", "network", "status") if c in cols]
    rows = conn.execute(f"SELECT {','.join(sel_cols)} FROM tvmaze_show").fetchall()
    print(f"[tvmaze] rows = {len(rows)}", flush=True)
    hit = 0; touched = []
    for i, r in enumerate(rows):
        d = dict(zip(sel_cols, r))
        sid = d.get(idc)
        year = None
        prem = d.get("premiered")
        if prem and len(str(prem)) >= 4:
            try: year = int(str(prem)[:4])
            except Exception: pass
        tid = pick(idx.get(norm(d.get("name")), []), year)
        if not tid: continue
        hit += 1
        add_rating(conn, tid, "tvmaze", d.get("rating"), None)
        add_source(conn, tid, "tvmaze", sid, f"https://www.tvmaze.com/shows/{sid}")
        add_ext(conn, tid, "tvmaze_network", d.get("network"), "tvmaze")
        g = d.get("genres")
        if g:
            try:
                tl = json.loads(g) if isinstance(g, str) and g.startswith("[") else [g]
                add_tags(conn, tid, [str(x) for x in tl][:20], "tvmaze")
            except Exception: pass
        touched.append(tid)
        if (i + 1) % 2000 == 0: print(f"  [tvmaze] {i+1}/{len(rows)} hit={hit}", flush=True)
    mark_sources(conn, touched)
    print(f"[tvmaze] DONE hit={hit}", flush=True)

def report(conn):
    print("=== titles ===", conn.execute("select count(*) from titles").fetchone()[0])
    for c in ("douban_id", "imdb_id", "bangumi_id", "anilist_id"):
        print(f"  {c} not null:", conn.execute(f"select count(*) from titles where {c} is not null").fetchone()[0])
    for t in ("title_ratings", "title_tags", "title_sources", "title_ext", "title_crew_ext"):
        print(f"  {t}:", conn.execute(f"select count(*) from {t}").fetchone()[0])
    print("  rating by source:", conn.execute("select source,count(*) from title_ratings group by source").fetchall())
    print("  multi-source titles:", conn.execute("select count(*) from titles where source_count>=2").fetchone()[0])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="douban")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    conn = get_conn()
    if a.source == "report":
        report(conn); return
    idx, maps, n = build_index(conn)
    print(f"[index] titles={n} keys={len(idx)} imdb={len(maps['imdb_id'])} douban={len(maps['douban_id'])}", flush=True)
    t0 = time.time()
    if a.source == "douban": fusion_douban(conn, idx, maps, a.limit)
    elif a.source == "imdb": fusion_imdb(conn, idx, maps)
    elif a.source == "bangumi": fusion_bangumi(conn, idx, maps)
    elif a.source == "anilist": fusion_anilist(conn, idx, maps)
    elif a.source == "tvmaze": fusion_tvmaze(conn, idx, maps)
    elif a.source == "all":
        fusion_douban(conn, idx, maps, a.limit)
        fusion_imdb(conn, idx, maps)
        fusion_bangumi(conn, idx, maps)
        fusion_anilist(conn, idx, maps)
        fusion_tvmaze(conn, idx, maps)
    print(f"[fusion {a.source}] done in {round(time.time()-t0,1)}s", flush=True)
    report(conn)

if __name__ == "__main__":
    main()
