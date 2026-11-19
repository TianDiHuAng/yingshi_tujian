# -*- coding: utf-8 -*-
"""IMDb 扩展数据集：title.akas（各地区标题/中文名）、title.principals（演员角色名）、title.episode（分集）
下载并解析为 JSONL，供后续统一入库。
"""
import os, sys, gzip, csv, json, time, io, argparse
import requests
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

BASE = "https://datasets.imdbws.com/"
IMDB_DIR = os.path.join(ROOT, "data", "imdb")
OUT_DIR = os.path.join(ROOT, "data")
os.makedirs(IMDB_DIR, exist_ok=True)

FILES = {
    "title.akas.tsv.gz": 0,
    "title.principals.tsv.gz": 0,
    "title.episode.tsv.gz": 0,
}

def dl(name, rounds=80):
    path = os.path.join(IMDB_DIR, name)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        print(f"[skip] {name} {os.path.getsize(path)//1048576}MB", flush=True)
        return path
    url = BASE + name
    part = path + ".part"
    try:
        total = int(requests.head(url, timeout=60).headers.get("Content-Length") or 0)
    except Exception:
        total = 0
    print(f"[dl] {url} total={total//1048576}MB", flush=True)
    t0 = time.time()
    for attempt in range(rounds):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if total and have >= total:
            break
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(30, 120)) as r:
                if r.status_code not in (200, 206):
                    print(f"   status {r.status_code} retry", flush=True); time.sleep(5); continue
                mode = "ab" if (have and r.status_code == 206) else "wb"
                if mode == "wb": have = 0
                last = time.time()
                with open(part, mode) as f:
                    for chunk in r.iter_content(1024 * 256):
                        if chunk: f.write(chunk); have += len(chunk)
                        if time.time() - last > 15:
                            last = time.time()
                            print(f"   {name} {have//1048576}MB/{total//1048576}MB "
                                  f"{round(have/1048576/max(time.time()-t0,1),2)}MB/s", flush=True)
        except Exception as e:
            print(f"   [retry {attempt}] {str(e)[:110]} have={have//1048576}MB", flush=True)
            time.sleep(3); continue
        if total and os.path.exists(part) and os.path.getsize(part) >= total:
            break
    if os.path.exists(part):
        got = os.path.getsize(part)
        if total and got < total * 0.999:
            print(f"[dl incomplete] {name} {got//1048576}/{total//1048576}MB", flush=True)
            return None
        os.replace(part, path)
        print(f"[dl done] {name} {os.path.getsize(path)//1048576}MB in {round(time.time()-t0,1)}s", flush=True)
        return path
    return None

def parse_akas(path):
    """titleId, ordering, title, region, language, types, attributes, isOriginalTitle"""
    out = os.path.join(OUT_DIR, "imdb_akas.jsonl")
    n = 0
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f, \
         open(out, "w", encoding="utf-8") as w:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(rd, None)
        for row in rd:
            if len(row) < 8: continue
            tid, _, title, region, lang, types, attrs, isorig = row[:8]
            if not title: continue
            rec = {"imdb_id": tid, "title": title, "region": region, "language": lang,
                   "types": types, "is_original": isorig}
            w.write(json.dumps(rec, ensure_ascii=False) + "\n"); n += 1
            if n % 2000000 == 0: print(f"   akas {n}", flush=True)
    print(f"[akas] rows={n} -> {out}", flush=True)
    return out

def parse_principals(path):
    """tconst, ordering, nconst, category, job, characters"""
    out = os.path.join(OUT_DIR, "imdb_principals.jsonl")
    n = 0
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f, \
         open(out, "w", encoding="utf-8") as w:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(rd, None)
        for row in rd:
            if len(row) < 6: continue
            tid, order, nid, cat, job, chars = row[:6]
            if not nid: continue
            rec = {"imdb_id": tid, "ordering": order, "nconst": nid, "category": cat,
                   "job": job, "characters": chars.replace('"', "") if chars else ""}
            w.write(json.dumps(rec, ensure_ascii=False) + "\n"); n += 1
            if n % 3000000 == 0: print(f"   principals {n}", flush=True)
    print(f"[principals] rows={n} -> {out}", flush=True)
    return out

def parse_episode(path):
    out = os.path.join(OUT_DIR, "imdb_episode.jsonl")
    n = 0
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f, \
         open(out, "w", encoding="utf-8") as w:
        rd = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(rd, None)
        for row in rd:
            if len(row) < 4: continue
            t, parent, season, ep = row[:4]
            w.write(json.dumps({"imdb_id": t, "parent_id": parent, "season": season, "episode": ep}, ensure_ascii=False) + "\n")
            n += 1
    print(f"[episode] rows={n} -> {out}", flush=True)
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    todo = a.only.split(",") if a.only else list(FILES)
    for name in todo:
        if not name.endswith(".gz"): name = name + ".tsv.gz"
        p = dl(name)
        if "akas" in name: parse_akas(p)
        elif "principals" in name: parse_principals(p)
        elif "episode" in name: parse_episode(p)
    print("[imdb-ext] DONE", flush=True)
