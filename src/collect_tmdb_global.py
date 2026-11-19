# -*- coding: utf-8 -*-
"""TMDB 全球扩展采集：多国 × 年份 × 类型
复用 collector.run_collect，仅扩大国家范围与分片上限
"""
import os, sys, argparse, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collector

# 分批次推进：核心 -> 次级 -> 长尾
TIER1 = ["CN", "HK", "TW", "JP", "KR", "US", "GB", "FR", "DE", "IT", "ES", "IN",
         "RU", "CA", "AU", "BR", "MX", "TH", "TR", "AR"]
TIER2 = ["SE", "DK", "NO", "FI", "NL", "BE", "CH", "AT", "PL", "CZ", "HU", "RO",
         "GR", "PT", "IE", "IL", "IR", "SA", "AE", "EG", "ZA", "ID", "MY", "PH",
         "SG", "VN", "PK", "BD", "UA", "CL", "CO", "PE", "NZ", "NG", "KE"]
TIER3 = ["MO", "MN", "KZ", "BY", "LT", "LV", "EE", "IS", "HR", "RS", "SI", "SK",
         "BG", "VE", "CU", "EC", "BO", "UY", "PY", "CR", "PA", "DO", "GT", "HN",
         "SV", "NI", "PR", "JM", "TT", "FJ", "MA", "DZ", "TN", "LY", "ET", "GH",
         "UG", "TZ", "ZW", "SN", "CI", "CM", "AO", "MZ", "MU", "LB", "JO", "KW",
         "QA", "BH", "OM", "YE", "IQ", "SY", "AF", "LK", "NP", "MM", "KH", "LA",
         "BN", "BT", "MV", "TL", "PG", "GU", "MT", "CY", "LU", "MC", "AD", "SM"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", default="1", choices=["1", "2", "3", "all"])
    ap.add_argument("--limit", type=int, default=400, help="每分片最多取条数")
    ap.add_argument("--year-min", type=int, default=1900)
    ap.add_argument("--year-max", type=int, default=2026)
    ap.add_argument("--media", default="movie,tv")
    a = ap.parse_args()
    groups = {"1": TIER1, "2": TIER2, "3": TIER3, "all": TIER1 + TIER2 + TIER3}
    countries = groups[a.tier]
    print(f"[tmdb-global] tier={a.tier} countries={len(countries)} limit={a.limit}", flush=True)
    for co in countries:
        print(f"===== COUNTRY {co} =====", flush=True)
        try:
            collector.run_collect(media_types=tuple(a.media.split(",")), countries=(co,),
                                  year_min=a.year_min, year_max=a.year_max, limit=a.limit)
        except Exception as e:
            print(f"[ERR] {co}: {type(e).__name__} {e}", flush=True)
            time.sleep(5)
    print("[tmdb-global] DONE", flush=True)
