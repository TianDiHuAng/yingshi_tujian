# -*- coding: utf-8 -*-
"""增量更新：基于 TMDB changes 接口拉取近期变更条目并刷新入库"""
import datetime
import sys
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

from config import API_KEY, BASE_URL, REQ_TIMEOUT, MAX_WORKERS
from collector import get_conn, fetch_detail, save_title, log


def http(path, **params):
    params["api_key"] = API_KEY
    for attempt in range(3):
        try:
            r = requests.get(BASE_URL + path, params=params, timeout=REQ_TIMEOUT)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                import time
                time.sleep(3)
                continue
        except Exception:
            import time
            time.sleep(2)
    return {}


def changed_ids(mt, start, end):
    """拉取指定日期区间的变更 ID"""
    ids, page, total_pages = [], 1, 1
    while page <= total_pages and page <= 500:
        d = http(f"/{mt}/changes", start_date=start, end_date=end, page=page)
        ids.extend(x["id"] for x in d.get("results", []))
        total_pages = d.get("total_pages", 1)
        page += 1
    return ids


def run_incremental(days_back=14):
    conn = get_conn()
    conn.execute("CREATE TABLE IF NOT EXISTS sync_state(k TEXT PRIMARY KEY, v TEXT)")
    row = conn.execute("SELECT v FROM sync_state WHERE k='last_sync'").fetchone()

    now = datetime.datetime.utcnow()
    if row and row[0]:
        start = row[0]
    else:
        start = (now - datetime.timedelta(days=days_back)).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    if start >= end:
        log(f"上次同步 {start} 已是最新，无需更新")
        conn.close()
        return 0

    log(f"增量区间 {start} ~ {end}")
    total = 0
    for mt in ("movie", "tv"):
        ids = changed_ids(mt, start, end)
        log(f"{mt} 变更 {len(ids)} 条")
        if not ids:
            continue
        saved = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futs = {ex.submit(fetch_detail, mt, tid): tid for tid in ids}
            for f in as_completed(futs):
                d = f.result()
                if not d:
                    continue
                try:
                    save_title(conn, mt, d)
                    saved += 1
                    if saved % 100 == 0:
                        conn.commit()
                        log(f"  {mt} 已更新 {saved}/{len(ids)}")
                except Exception as e:
                    log(f"  update error {futs[f]}: {type(e).__name__} {e}")
        conn.commit()
        total += saved
        log(f"{mt} 更新完成 {saved} 条")

    conn.execute("INSERT OR REPLACE INTO sync_state(k,v) VALUES('last_sync',?)", (end,))
    conn.commit()
    conn.close()
    log(f"增量更新完成，共更新 {total} 条")
    return total


if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
    run_incremental(days)
