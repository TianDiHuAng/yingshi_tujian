# -*- coding: utf-8 -*-
"""用本地 bangumi_item 反查关联动漫条目，回填中文简介与评分（纯本地，零网络）
用法:
  python bgm_item_backfill.py            # dry-run 统计
  python bgm_item_backfill.py --apply    # 实际写库
"""
import sqlite3, re, sys, os, time

DB = r'E:\ai_project\marvis_project\影视\data\media.db'
APPLY = ('--apply' in sys.argv) or os.environ.get('BGM_APPLY') == '1'

PUNCT = re.compile(r"[\s\-_:：·・・,，.。!！?？'\"‘’“”()（）\[\]【】~～/\\+&、；;]+")
SEASON = re.compile(r"(第[0-9一二三四五六七八九十]+季|[0-9]+(st|nd|rd|th)?\s*season|season\s*[0-9]+|剧场版|tv版|第[0-9一二三四五六七八九十]+期)", re.I)


def simp(s):
    if not s:
        return ''
    s = PUNCT.sub('', str(s)).lower()
    return s


def simp2(s):
    """更激进的归一键：去掉季/剧场版等后缀"""
    return simp(SEASON.sub('', str(s or '')))


def year_of(d):
    if not d:
        return None
    m = re.match(r'(\d{4})', str(d))
    return int(m.group(1)) if m else None


def main():
    conn = sqlite3.connect(DB, timeout=300, isolation_level=None)
    conn.execute('PRAGMA busy_timeout=300000')
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=NORMAL')
    cur = conn.cursor()

    rows = cur.execute("""SELECT bgm_id,name,name_cn,date,rating,rank_no,votes,summary
                          FROM bangumi_item""").fetchall()
    idx = {}    # 严格键：清理符号后完全相同
    idx2 = {}   # 宽松键：额外去掉季/剧场版后缀，命中时必须年份吻合
    for bgm_id, name, name_cn, date, rating, rank_no, votes, summary in rows:
        rec = (bgm_id, name, name_cn, year_of(date), rating, rank_no, votes, summary)
        for key in {simp(name), simp(name_cn)}:
            if key:
                idx.setdefault(key, []).append(rec)
        for key in {simp2(name), simp2(name_cn)}:
            if key:
                idx2.setdefault(key, []).append(rec)
    print('bangumi_item=%d, 严格键=%d, 宽松键=%d' % (len(rows), len(idx), len(idx2)))

    titles = cur.execute("""SELECT id, title, title_zh, title_zh_s, original_title, year, title_en
                            FROM titles WHERE is_anime=1""").fetchall()
    print('待匹配动漫=%d' % len(titles))

    hit = amb = 0
    stat = {'zh': 0, 'score': 0}
    plan = []
    t0 = time.time()
    for tid, title, title_zh, title_zh_s, orig, year, title_en in titles:
        cand = None
        # 第一轮：严格键
        for nm in (title_zh_s, title_zh, title, orig, title_en):
            key = simp(nm)
            if not key:
                continue
            lst = idx.get(key)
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
        # 第二轮：宽松键（去季/剧场版后缀），必须年份吻合
        if not cand and year:
            for nm in (title_zh_s, title_zh, title, orig, title_en):
                key = simp2(nm)
                if not key:
                    continue
                lst = idx2.get(key)
                if not lst:
                    continue
                same = [r for r in lst if r[3] and abs(r[3] - year) <= 1]
                if len(same) == 1:
                    cand = same[0]
                    break
        if not cand:
            continue
        hit += 1
        bgm_id, nm, nm_cn, by, rating, rank_no, votes, summary = cand
        plan.append((tid, bgm_id, rating, rank_no, summary))
        if summary and len(summary.strip()) >= 10:
            stat['zh'] += 1
        if rating and rating > 0:
            stat['score'] += 1

    print('命中=%d 歧义跳过=%d 可补中文简介=%d 可补评分=%d 耗时=%.1fs'
          % (hit, amb, stat['zh'], stat['score'], time.time() - t0))

    if not APPLY:
        print('[dry-run] 未写库，确认后加 --apply')
        for x in plan[:5]:
            print('  样例 tid=%s bgm=%s rating=%s summary=%s' % (x[0], x[1], x[2], (x[4] or '')[:30]))
        conn.close()
        return

    n = 0
    for tid, bgm_id, rating, rank_no, summary in plan:
        if summary and len(summary.strip()) >= 10:
            cur.execute("""UPDATE titles SET overview_zh=?
                           WHERE id=? AND (overview_zh IS NULL OR overview_zh='')""",
                        (summary.strip(), tid))
        if rating and rating > 0:
            cur.execute("""UPDATE titles SET bangumi_id=COALESCE(bangumi_id,?),
                           bangumi_score=?, bangumi_rank=COALESCE(?,bangumi_rank) WHERE id=?""",
                        (bgm_id, rating, rank_no, tid))
        cur.execute("UPDATE bangumi_item SET title_id=? WHERE bgm_id=?", (tid, bgm_id))
        n += 1
        if n % 2000 == 0:
            if conn.in_transaction:
                conn.commit()
            print('  committed %d' % n)
    if conn.in_transaction:
        conn.commit()
    print('写入完成 %d 条' % n)
    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    conn.close()


if __name__ == '__main__':
    main()
