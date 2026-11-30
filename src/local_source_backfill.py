# -*- coding: utf-8 -*-
"""本地源回填：AniList / TVmaze 反查关联并回填简介与评分（纯本地，零网络）
用法:
  python local_source_backfill.py --source anilist            # dry-run
  python local_source_backfill.py --source anilist --apply
  python local_source_backfill.py --source tvmaze --apply
"""
import sqlite3, re, sys, os, html

DB = r'E:\ai_project\marvis_project\影视\data\media.db'
PUNCT = re.compile(r"[\s\-_:：·・・,，.。!！?？'\"‘’“”()（）\[\]【】~～/\\+&、；;]+")
TAG = re.compile(r"<[^>]+>")


def simp(s):
    if not s:
        return ''
    return PUNCT.sub('', str(s)).lower()


def clean_html(s):
    if not s:
        return ''
    s = TAG.sub(' ', str(s))
    s = html.unescape(s)
    return re.sub(r'\s+', ' ', s).strip()


def year_of(d):
    if not d:
        return None
    m = re.match(r'(\d{4})', str(d))
    return int(m.group(1)) if m else None


def build_index(src, cur):
    idx = {}
    if src == 'anilist':
        rows = cur.execute("""SELECT anilist_id,title_romaji,title_english,title_native,
                              synonyms,start_date,average_score,description FROM anilist_item""").fetchall()
        for aid, romaji, en, native, syn, sd, score, desc in rows:
            rec = (aid, score, clean_html(desc), year_of(sd))
            names = [romaji, en, native]
            if syn:
                try:
                    import json
                    names += [str(x) for x in json.loads(syn)]
                except Exception:
                    pass
            for nm in names:
                k = simp(nm)
                if k:
                    idx.setdefault(k, []).append(rec)
    else:  # tvmaze
        rows = cur.execute("""SELECT show_id,name,premiered,rating,summary FROM tvmaze_show""").fetchall()
        for sid, name, prem, rating, summary in rows:
            rec = (sid, rating, clean_html(summary), year_of(prem))
            k = simp(name)
            if k:
                idx.setdefault(k, []).append(rec)
    return idx


def main():
    src = 'anilist'
    for i, a in enumerate(sys.argv):
        if a == '--source' and i + 1 < len(sys.argv):
            src = sys.argv[i + 1]
    apply_ = ('--apply' in sys.argv) or os.environ.get('LSB_APPLY') == '1'

    conn = sqlite3.connect(DB, timeout=300, isolation_level=None)
    conn.execute('PRAGMA busy_timeout=300000')
    conn.execute('PRAGMA journal_mode=WAL')
    cur = conn.cursor()
    idx = build_index(src, cur)
    print('%s 索引键=%d' % (src, len(idx)))

    if src == 'anilist':
        rows = cur.execute("""SELECT id,title,title_zh,original_title,title_en,year
                              FROM titles WHERE is_anime=1""").fetchall()
    else:
        rows = cur.execute("""SELECT id,title,title_zh,original_title,title_en,year
                              FROM titles WHERE is_anime=0""").fetchall()
    print('待匹配=%d' % len(rows))

    plan, amb = [], 0
    for tid, title, title_zh, orig, title_en, year in rows:
        cand = None
        for nm in (title_en, orig, title, title_zh):
            k = simp(nm)
            if not k:
                continue
            lst = idx.get(k)
            if not lst:
                continue
            if len(lst) == 1:
                cand = lst[0]
            else:
                same = [r for r in lst if year and r[3] and abs(r[3] - year) <= 1]
                if len(same) == 1:
                    cand = same[0]
                else:
                    amb += 1
            if cand:
                break
        if cand:
            plan.append((tid,) + cand)

    desc_n = sum(1 for p in plan if p[3] and len(p[3]) >= 20)
    score_n = sum(1 for p in plan if p[2] and p[2] > 0)
    print('命中=%d 歧义=%d 有简介=%d 有评分=%d' % (len(plan), amb, desc_n, score_n))
    for p in plan[:3]:
        print('  样例', p[0], p[2], (p[3] or '')[:40])
    if not apply_:
        print('[dry-run] 未写库')
        conn.close()
        return

    n = 0
    for tid, src_id, score, desc, _yr in plan:
        if desc and len(desc) >= 20:
            cur.execute("""UPDATE titles SET overview=?
                           WHERE id=? AND (overview IS NULL OR overview='')""", (desc, tid))
        if src == 'anilist' and score and score > 0:
            cur.execute("""UPDATE titles SET anilist_id=COALESCE(anilist_id,?), anilist_score=?
                           WHERE id=?""", (src_id, round(score / 10.0, 1), tid))
        n += 1
        if n % 2000 == 0:
            if conn.in_transaction:
                conn.commit()
            print('  committed', n)
    if conn.in_transaction:
        conn.commit()
    print('写入完成 %d 条' % n)
    conn.close()


if __name__ == '__main__':
    main()
