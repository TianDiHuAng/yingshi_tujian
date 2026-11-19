# -*- coding: utf-8 -*-
"""将 Bangumi / AniList / TVmaze 已采集的原始数据融合进 titles
策略：名称归一化精确匹配 + 年份消歧；TVmaze 优先用 imdb_id 桥接
"""
import os, sys, sqlite3, unicodedata, re, json, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT
DB = os.path.join(ROOT, "data", "media.db")

_punc = re.compile(r"[\s\-_·:：,，.。!！?？()（）\[\]【】/\\&+~`|<>《》\u3000]+")
_quotes = "\u0027\u0022\u201c\u201d\u2018\u2019"


def norm(s):
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s).lower()
    for q in _quotes:
        s = s.replace(q, "")
    s = _punc.sub("", s)
    return s


def year_of(d):
    if not d:
        return None
    m = re.match(r"(\d{4})", str(d))
    return int(m.group(1)) if m else None


def main():
    conn = sqlite3.connect(DB, timeout=600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA busy_timeout=600000")
    stat = {"bgm": 0, "al": 0, "tv_imdb": 0, "tv_name": 0}

    # ---------- Bangumi ----------
    bgm = {}
    for bgm_id, name, name_cn, date, platform, rating, rank_no, votes, summary, eps in conn.execute(
            "SELECT bgm_id,name,name_cn,date,platform,rating,rank_no,votes,summary,eps FROM bangumi_item"):
        rec = (bgm_id, rating, rank_no, votes, name_cn, year_of(date), summary, platform)
        for k in (name, name_cn):
            n = norm(k)
            if len(n) >= 2:
                bgm.setdefault(n, []).append(rec)
    print("[bgm] index keys:", len(bgm), flush=True)

    rows = conn.execute("""SELECT id,title,title_zh,original_title,year,media_type
        FROM titles WHERE (category='动漫动画' OR is_anime=1) AND bangumi_id IS NULL""").fetchall()
    print("[bgm] candidates:", len(rows), flush=True)
    batch = []
    for tid, t, tz, ot, y, mt in rows:
        cands = []
        for k in (ot, t, tz):
            n = norm(k)
            if len(n) >= 2 and n in bgm:
                cands = bgm[n]
                break
        if not cands:
            continue
        pick = cands[0]
        if len(cands) > 1 and y:
            same = [c for c in cands if c[5] and abs(c[5] - y) <= 1]
            pick = same[0] if same else None
        if not pick:
            continue
        bgm_id, rating, rank_no, votes, name_cn, cy, summary, platform = pick
        batch.append((bgm_id, rating, rank_no, name_cn, summary, tid))
        stat["bgm"] += 1
        if len(batch) >= 300:
            flush_bgm(conn, batch); batch = []
    if batch:
        flush_bgm(conn, batch)
    print("[bgm] matched:", stat["bgm"], flush=True)

    # ---------- AniList ----------
    al = {}
    for aid, mal, ro, en, nat, syn, fmt, sy, score, pop, desc, cover in conn.execute(
            "SELECT anilist_id,id_mal,title_romaji,title_english,title_native,synonyms,format,"
            "season_year,average_score,popularity,description,cover FROM anilist_item"):
        rec = (aid, mal, score, pop, desc, cover, sy)
        names = [ro, en, nat]
        if syn:
            try:
                names += json.loads(syn) if syn.strip().startswith("[") else syn.split(",")
            except Exception:
                pass
        for k in names:
            n = norm(k)
            if len(n) >= 2:
                al.setdefault(n, []).append(rec)
    print("[al] index keys:", len(al), flush=True)
    rows = conn.execute("""SELECT id,title,title_zh,original_title,year,tagline
        FROM titles WHERE (category='动漫动画' OR is_anime=1) AND anilist_id IS NULL""").fetchall()
    batch = []
    for tid, t, tz, ot, y, tg in rows:
        cands = []
        for k in (ot, t, tz):
            n = norm(k)
            if len(n) >= 2 and n in al:
                cands = al[n]
                break
        if not cands:
            continue
        pick = cands[0]
        if len(cands) > 1 and y:
            same = [c for c in cands if c[6] and abs(c[6] - y) <= 1]
            pick = same[0] if same else None
        if not pick:
            continue
        aid, mal, score, pop, desc, cover, sy = pick
        batch.append((aid, score, desc, cover, tid))
        stat["al"] += 1
        if len(batch) >= 300:
            flush_al(conn, batch); batch = []
    if batch:
        flush_al(conn, batch)
    print("[al] matched:", stat["al"], flush=True)

    # ---------- TVmaze：imdb_id 桥接 ----------
    tv = conn.execute("""SELECT s.show_id, s.rating, s.summary, s.image, s.imdb_id, s.name, s.premiered, t.id
        FROM tvmaze_show s JOIN titles t ON t.imdb_id = s.imdb_id AND s.imdb_id IS NOT NULL AND s.imdb_id<>''""").fetchall()
    batch = []
    for show_id, rating, summary, image, imdb, name, prem, tid in tv:
        batch.append((show_id, rating, summary, image, tid))
        stat["tv_imdb"] += 1
        if len(batch) >= 300:
            flush_tv(conn, batch); batch = []
    if batch:
        flush_tv(conn, batch)
    print("[tvmaze] imdb matched:", stat["tv_imdb"], flush=True)

    # 剩余 TVmaze 按名称匹配电视剧
    rest = conn.execute("""SELECT s.show_id,s.name,s.premiered,s.rating,s.summary,s.image
        FROM tvmaze_show s WHERE s.title_id IS NULL""").fetchall()
    if rest:
        idx = {}
        for tid, t, ot, y in conn.execute(
                "SELECT id,title,original_title,year FROM titles WHERE media_type='tv'"):
            for k in (t, ot):
                nk = norm(k)
                if len(nk) >= 3:
                    idx.setdefault(nk, []).append((tid, y))
        batch = []
        for show_id, name, prem, rating, summary, image in rest:
            nk = norm(name)
            cands = idx.get(nk)
            if not cands:
                continue
            py = year_of(prem)
            pick = cands[0][0]
            if len(cands) > 1 and py:
                same = [c for c in cands if c[1] and abs(c[1] - py) <= 1]
                if not same:
                    continue
                pick = same[0][0]
            batch.append((show_id, rating, summary, image, pick))
            stat["tv_name"] += 1
            if len(batch) >= 300:
                flush_tv(conn, batch); batch = []
        if batch:
            flush_tv(conn, batch)
    print("[tvmaze] name matched:", stat["tv_name"], flush=True)

    print("[fusion] 完成:", stat, flush=True)
    print("[fusion] bangumi 覆盖:", conn.execute("SELECT count(*) FROM titles WHERE bangumi_id IS NOT NULL").fetchone()[0], flush=True)
    print("[fusion] anilist 覆盖:", conn.execute("SELECT count(*) FROM titles WHERE anilist_id IS NOT NULL").fetchone()[0], flush=True)
    print("[fusion] 动漫中文名:", conn.execute("SELECT count(*) FROM titles WHERE category='动漫动画' AND title_zh IS NOT NULL AND title_zh<>''").fetchone()[0], flush=True)
    conn.close()


def flush_bgm(conn, batch):
    conn.execute("BEGIN")
    try:
        for bgm_id, rating, rank_no, name_cn, summary, tid in batch:
            conn.execute("""UPDATE titles SET
                bangumi_id=?, bangumi_score=?, bangumi_rank=?,
                title_zh=COALESCE(NULLIF(title_zh,''),?),
                overview=COALESCE(NULLIF(overview,''),?),
                source_count=COALESCE(source_count,1)+1,
                sources=CASE WHEN COALESCE(sources,'') LIKE '%bangumi%' THEN sources
                             ELSE COALESCE(sources,'')||',bangumi' END,
                updated_at=datetime('now','localtime') WHERE id=?""",
                         (bgm_id, rating, rank_no, name_cn, summary, tid))
            conn.execute("""INSERT OR REPLACE INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,updated_at)
                VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))""", (tid, "bangumi", rating, rating, 10, None, rank_no))
        conn.execute("COMMIT")
    except Exception as e:
        conn.execute("ROLLBACK")
        print("  [bgm-err]", e, flush=True)


def flush_al(conn, batch):
    conn.execute("BEGIN")
    try:
        for aid, score, desc, cover, tid in batch:
            conn.execute("""UPDATE titles SET
                anilist_id=?, anilist_score=?,
                overview=COALESCE(NULLIF(overview,''),?),
                poster_path=COALESCE(NULLIF(poster_path,''),?),
                source_count=COALESCE(source_count,1)+1,
                sources=CASE WHEN COALESCE(sources,'') LIKE '%anilist%' THEN sources
                             ELSE COALESCE(sources,'')||',anilist' END,
                updated_at=datetime('now','localtime') WHERE id=?""",
                         (aid, (score / 10.0 if score and score > 10 else score), desc, cover, tid))
            conn.execute("""INSERT OR REPLACE INTO title_ratings(title_id,source,score,raw_score,scale,updated_at)
                VALUES(?,?,?,?,?,datetime('now','localtime'))""",
                         (tid, "anilist", (score / 10.0 if score and score > 10 else score), score, 100))
        conn.execute("COMMIT")
    except Exception as e:
        conn.execute("ROLLBACK")
        print("  [al-err]", e, flush=True)


def flush_tv(conn, batch):
    conn.execute("BEGIN")
    try:
        for show_id, rating, summary, image, tid in batch:
            conn.execute("""UPDATE titles SET
                overview=COALESCE(NULLIF(overview,''),?),
                source_count=COALESCE(source_count,1)+1,
                sources=CASE WHEN COALESCE(sources,'') LIKE '%tvmaze%' THEN sources
                             ELSE COALESCE(sources,'')||',tvmaze' END,
                updated_at=datetime('now','localtime') WHERE id=?""",
                         (summary, tid))
            conn.execute("""INSERT OR REPLACE INTO title_ratings(title_id,source,score,raw_score,scale,updated_at)
                VALUES(?,?,?,?,?,datetime('now','localtime'))""",
                         (tid, "tvmaze", rating, rating, 10))
        conn.execute("COMMIT")
    except Exception as e:
        conn.execute("ROLLBACK")
        print("  [tv-err]", e, flush=True)


if __name__ == "__main__":
    main()
