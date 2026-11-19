# -*- coding: utf-8 -*-
"""清洗并重做 Bangumi / AniList 匹配（严格规则，避免短名撞库）"""
import os, sys, sqlite3, unicodedata, re, json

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
    return _punc.sub("", s)


def min_len(n):
    """中文 4 字 / 拉丁 6 字符起才允许无年份兜底"""
    cjk = sum(1 for ch in n if "\u4e00" <= ch <= "\u9fff")
    return 4 if cjk >= 2 else 6


def year_of(d):
    if not d:
        return None
    m = re.match(r"(\d{4})", str(d))
    return int(m.group(1)) if m else None


def clean_sources(conn):
    """从 sources 字段移除 bangumi/anilist 标记并重算 source_count"""
    rows = conn.execute("SELECT id, sources, source_count FROM titles WHERE COALESCE(sources,'')<>''").fetchall()
    upd = []
    for tid, src, cnt in rows:
        parts = [p for p in (src or "").split(",") if p and p not in ("bangumi", "anilist")]
        if len(parts) != len((src or "").split(",")):
            new = ",".join(parts)
            upd.append((new, len(parts) if parts else None, tid))
    conn.execute("BEGIN")
    for new, cnt, tid in upd:
        conn.execute("UPDATE titles SET sources=?, source_count=? WHERE id=?", (new, cnt, tid))
    conn.execute("COMMIT")
    print("[clean] sources 修正:", len(upd), flush=True)


def match_bangumi(conn):
    idx = {}
    for bgm_id, name, name_cn, date, rating, rank_no, summary in conn.execute(
            "SELECT bgm_id,name,name_cn,date,rating,rank_no,summary FROM bangumi_item"):
        y = year_of(date)
        rec = (bgm_id, rating, rank_no, name_cn, y, summary)
        for k in (name, name_cn):
            n = norm(k)
            if len(n) >= 2:
                idx.setdefault(n, []).append(rec)
    rows = conn.execute("""SELECT id,title,title_zh,original_title,year FROM titles
        WHERE (category='动漫动画' OR is_anime=1) AND bangumi_id IS NULL""").fetchall()
    batch, hit, skip = [], 0, 0
    for tid, t, tz, ot, y in rows:
        cands = []
        for k in (ot, t, tz):
            n = norm(k)
            if len(n) >= 2 and n in idx:
                cands = idx[n]
                break
        if not cands:
            continue
        ok = []
        if y:
            ok = [c for c in cands if c[4] and abs(c[4] - y) <= 1]
        if not ok:
            uniq = {c[0] for c in cands}
            if len(uniq) == 1 and len(norm(ot or t or tz)) >= min_len(norm(ot or t or tz)):
                ok = cands[:1]
        if not ok:
            skip += 1
            continue
        bgm_id, rating, rank_no, name_cn, cy, summary = ok[0]
        batch.append((bgm_id, rating, rank_no, name_cn, summary, tid))
        hit += 1
        if len(batch) >= 400:
            flush_bgm(conn, batch); batch = []
    if batch:
        flush_bgm(conn, batch)
    print("[bgm] 命中:", hit, "拒绝(歧义):", skip, flush=True)


def flush_bgm(conn, batch):
    conn.execute("BEGIN")
    for bgm_id, rating, rank_no, name_cn, summary, tid in batch:
        conn.execute("""UPDATE titles SET bangumi_id=?, bangumi_score=?, bangumi_rank=?,
            title_zh=COALESCE(NULLIF(title_zh,''),?),
            overview=COALESCE(NULLIF(overview,''),?),
            source_count=COALESCE(source_count,0)+1,
            sources=CASE WHEN COALESCE(sources,'')='' THEN 'bangumi' ELSE sources||',bangumi' END,
            updated_at=datetime('now','localtime') WHERE id=?""",
                     (bgm_id, rating, rank_no, name_cn, summary, tid))
        conn.execute("""INSERT OR REPLACE INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,updated_at)
            VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))""",
                     (tid, "bangumi", rating, rating, 10, None, rank_no))
    conn.execute("COMMIT")


def match_anilist(conn):
    idx = {}
    for aid, ro, en, nat, syn, sy, score, desc, cover in conn.execute(
            "SELECT anilist_id,title_romaji,title_english,title_native,synonyms,season_year,average_score,description,cover FROM anilist_item"):
        rec = (aid, score, desc, cover, sy)
        names = [ro, en, nat]
        if syn and syn.strip().startswith("["):
            try:
                names += json.loads(syn)
            except Exception:
                pass
        for k in names:
            n = norm(k)
            if len(n) >= 3:
                idx.setdefault(n, []).append(rec)
    rows = conn.execute("""SELECT id,title,title_zh,original_title,year FROM titles
        WHERE (category='动漫动画' OR is_anime=1) AND anilist_id IS NULL""").fetchall()
    batch, hit = [], 0
    for tid, t, tz, ot, y in rows:
        cands = []
        for k in (ot, t, tz):
            n = norm(k)
            if len(n) >= 3 and n in idx:
                cands = idx[n]
                break
        if not cands:
            continue
        ok = []
        if y:
            ok = [c for c in cands if c[4] and abs(c[4] - y) <= 1]
        if not ok:
            uniq = {c[0] for c in cands}
            if len(uniq) == 1:
                ok = cands[:1]
        if not ok:
            continue
        aid, score, desc, cover, sy = ok[0]
        batch.append((aid, score, desc, cover, tid))
        hit += 1
        if len(batch) >= 400:
            flush_al(conn, batch); batch = []
    if batch:
        flush_al(conn, batch)
    print("[al] 命中:", hit, flush=True)


def flush_al(conn, batch):
    conn.execute("BEGIN")
    for aid, score, desc, cover, tid in batch:
        sc = (score / 10.0) if score and score > 10 else score
        conn.execute("""UPDATE titles SET anilist_id=?, anilist_score=?,
            overview=COALESCE(NULLIF(overview,''),?),
            poster_path=COALESCE(NULLIF(poster_path,''),?),
            source_count=COALESCE(source_count,0)+1,
            sources=CASE WHEN COALESCE(sources,'')='' THEN 'anilist' ELSE sources||',anilist' END,
            updated_at=datetime('now','localtime') WHERE id=?""",
                     (aid, sc, desc, cover, tid))
        conn.execute("""INSERT OR REPLACE INTO title_ratings(title_id,source,score,raw_score,scale,updated_at)
            VALUES(?,?,?,?,?,datetime('now','localtime'))""", (tid, "anilist", sc, score, 100))
    conn.execute("COMMIT")


def main():
    conn = sqlite3.connect(DB, timeout=900, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=900000")
    conn.execute("PRAGMA synchronous=OFF")
    print("[reset] 清空旧 bangumi/anilist 匹配", flush=True)
    conn.execute("BEGIN")
    conn.execute("DELETE FROM title_ratings WHERE source IN ('bangumi','anilist')")
    conn.execute("UPDATE titles SET bangumi_id=NULL, bangumi_score=NULL, bangumi_rank=NULL WHERE bangumi_id IS NOT NULL")
    conn.execute("UPDATE titles SET anilist_id=NULL, anilist_score=NULL WHERE anilist_id IS NOT NULL")
    conn.execute("COMMIT")
    clean_sources(conn)
    match_bangumi(conn)
    match_anilist(conn)
    print("[final] bgm:", conn.execute("SELECT count(*) FROM titles WHERE bangumi_id IS NOT NULL").fetchone()[0],
          "al:", conn.execute("SELECT count(*) FROM titles WHERE anilist_id IS NOT NULL").fetchone()[0],
          "动漫中文名:", conn.execute("SELECT count(*) FROM titles WHERE category='动漫动画' AND title_zh<>''").fetchone()[0],
          flush=True)
    conn.close()


if __name__ == "__main__":
    main()
