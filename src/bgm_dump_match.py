# -*- coding: utf-8 -*-
"""从 Bangumi 官方 dump 的 subject.jsonlines 中补齐动漫评分（离线全量匹配）"""
import os, sys, json, re, sqlite3, zipfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

DB = os.path.join(ROOT, "data", "media.db")
DUMP = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    r"C:\Users\Administrator\AppData\Roaming\Tencent\Marvis\User\3ADEED6C492EB53F77956396BC66C875\workspace\conv_7c4de50dd318492e9780a5ab6a868fb5\temp",
    "bgm_dump3.zip")

_t2s = None


def simp(s):
    global _t2s
    if not isinstance(s, str) or not s:
        return ""
    try:
        if _t2s is None:
            from opencc import OpenCC
            _t2s = OpenCC("t2s")
        s = _t2s.convert(s)
    except Exception:
        pass
    return re.sub(r"[\s\-_:：·・,，.。!！?？'\"“”‘’()（）\[\]【】~～/\\]+", "", s).lower()


def build_map():
    """流式扫描 dump，收集所有动画(type=2)且有评分的条目，建立名称->记录映射"""
    index = {}
    n = 0
    t0 = time.time()
    with zipfile.ZipFile(DUMP) as z:
        with z.open("subject.jsonlines") as f:
            for raw in f:
                n += 1
                try:
                    d = json.loads(raw)
                except Exception:
                    continue
                if str(d.get("type")) != "2":
                    continue
                try:
                    score = float(d.get("score") or 0)
                except Exception:
                    continue
                if score <= 0:
                    continue
                sd = d.get("score_details") or {}
                votes = 0
                if isinstance(sd, dict):
                    for k, v in sd.items():
                        if str(k).isdigit():
                            try:
                                votes += int(v)
                            except Exception:
                                pass
                try:
                    rank = int(str(d.get("rank") or "0"))
                except Exception:
                    rank = 0
                rec = (d.get("id"), d.get("name"), d.get("name_cn"), d.get("date"),
                       score, votes, rank)
                for nm in (d.get("name_cn"), d.get("name")):
                    k = simp(nm)
                    if not k:
                        continue
                    old = index.get(k)
                    if old is None or rec[5] > old[5]:
                        index[k] = rec
    print("dump 扫描完成 %d 行, 动画评分条目映射 %d 个, %.0fs" % (n, len(index), time.time() - t0), flush=True)
    return index


def main():
    index = build_map()
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    rows = conn.execute("""SELECT t.id, COALESCE(NULLIF(t.title_zh_s,''), NULLIF(t.title_zh,''), t.title),
            t.original_title, t.title
        FROM titles t
        LEFT JOIN title_ratings r ON r.title_id=t.id AND r.source='bangumi'
        WHERE t.is_anime=1 AND r.title_id IS NULL""").fetchall()
    print("待匹配", len(rows), flush=True)
    hit = 0
    t0 = time.time()
    conn.execute("BEGIN IMMEDIATE")
    for tid, zh, orig, title in rows:
        rec = index.get(simp(zh)) or index.get(simp(orig)) or index.get(simp(title))
        if not rec:
            continue
        bid, name, name_cn, date, score, votes, rank = rec
        conn.execute("""INSERT INTO title_ratings(title_id,source,score,raw_score,scale,vote_count,rank_no,url,updated_at)
            VALUES(?,?,?,?,?,?,?,?,datetime('now','localtime'))
            ON CONFLICT(title_id,source) DO UPDATE SET score=excluded.score, raw_score=excluded.raw_score,
            vote_count=excluded.vote_count, rank_no=excluded.rank_no, updated_at=excluded.updated_at""",
                     (tid, "bangumi", score, score, 10, votes, rank, "https://bgm.tv/subject/%s" % bid))
        conn.execute("UPDATE titles SET bangumi_id=COALESCE(bangumi_id,?), bangumi_score=?, bangumi_rank=COALESCE(?,bangumi_rank) WHERE id=?",
                     (bid, score, rank, tid))
        conn.execute("""INSERT INTO bangumi_item(bgm_id,name,name_cn,date,rating,rank_no,votes,updated_at)
            VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))
            ON CONFLICT(bgm_id) DO UPDATE SET name=excluded.name, name_cn=excluded.name_cn,
            rating=excluded.rating, rank_no=excluded.rank_no, votes=excluded.votes""",
                     (bid, name, name_cn, date, score, rank, votes))
        hit += 1
        if hit % 5000 == 0:
            conn.execute("COMMIT")
            conn.execute("BEGIN IMMEDIATE")
            print("  写入 %d, %.0fs" % (hit, time.time() - t0), flush=True)
    conn.execute("COMMIT")
    print("[done] 命中写入 %d / 待匹配 %d, 用时 %.0fs" % (hit, len(rows), time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
