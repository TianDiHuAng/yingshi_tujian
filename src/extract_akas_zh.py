# -*- coding: utf-8 -*-
"""从 IMDb akas（7.7GB）中抽取中文/华语地区别名 → data/akas_zh.jsonl"""
import os, sys, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT

SRC = os.path.join(ROOT, "data", "imdb_akas.jsonl")
OUT = os.path.join(ROOT, "data", "akas_zh.jsonl")
ZH_LANG = {"zh", "cn", "cmn", "yue", "zh-cn", "zh-tw", "zh-hk", "mandarin"}
ZH_REGION = {"CN", "TW", "HK", "MO", "SG"}

def main():
    t0 = time.time(); n = 0; kept = 0
    bad = 0
    with open(SRC, encoding="utf-8") as f, open(OUT, "w", encoding="utf-8") as o:
        for line in f:
            n += 1
            if n % 3000000 == 0:
                print(f"  [akas] read={n} kept={kept} {time.time()-t0:.0f}s", flush=True)
            if "\\N" not in line and '"zh"' not in line and '"CN"' not in line \
               and '"TW"' not in line and '"HK"' not in line and '"cn"' not in line:
                # 快速预筛：绝大多数英文行不含这些标记
                if "华" not in line and "\\u" not in line:
                    continue
            try:
                d = json.loads(line)
            except Exception:
                bad += 1; continue
            lang = (d.get("language") or "").lower()
            region = (d.get("region") or "").upper()
            title = d.get("title") or ""
            if not title: continue
            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in title)
            if lang in ZH_LANG or region in ZH_REGION or has_cjk:
                o.write(json.dumps({"id": d.get("imdb_id"), "t": title, "r": region,
                                    "l": lang, "orig": d.get("is_original") in (1, "1", True)},
                                   ensure_ascii=False) + "\n")
                kept += 1
    print(f"[akas] DONE read={n} kept={kept} bad={bad} elapsed={time.time()-t0:.0f}s", flush=True)
    print("[akas] out size MB =", round(os.path.getsize(OUT) / 1048576, 1), flush=True)

if __name__ == "__main__":
    main()
