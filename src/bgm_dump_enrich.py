# -*- coding: utf-8 -*-
"""用 Bangumi 官方 dump 补齐动漫中文名、日文名与别名（type=2）"""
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


def dump_aliases(infobox):
    """从 infobox 提取“别名”条目"""
    out = []
    if not infobox:
        return out
    m = re.search(r"\|别名\s*=([^\n]*(?:\n(?!\|)[^\n]*)*)", infobox)
    if not m:
        m = re.search(r"\|別名\s*=([^\n]*(?:\n(?!\|)[^\n]*)*)", infobox)
    if not m:
        return out
    for line in m.group(1).splitlines():
        s = line.strip().strip("{").strip("}").strip()
        s = re.sub(r"^\[|\]$", "", s).strip()
        if s and len(s) <= 80:
            out.append(s)
    return out


def main():
    conn = sqlite3.connect(DB, timeout=3600, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3600000")
    # 名称索引：只针对动漫条目
    rows = conn.execute("""SELECT id, title, original_title, title_zh, title_zh_s, zb_aliases, title_jp, year
        FROM titles WHERE is_anime=1""").fetchall()
    keymap = {}
    for r in rows:
        for nm in (r[1], r[2], r[3], r[4], r[6]):
            k = simp(nm)
            if k:
                keymap.setdefault(k, []).append(r[0])
    print("动漫条目 %d, 名称键 %d" % (len(rows), len(keymap)), flush=True)

    upd = {}
    alias_add = {}
    n = 0
    t0 = time.time()
    with zipfile.ZipFile(DUMP) as z, z.open("subject.jsonlines") as f:
        for raw in f:
            n += 1
            if b'"type":2' not in raw[:120]:
                continue
            try:
                d = json.loads(raw)
            except Exception:
                continue
            if d.get("type") != 2:
                continue
            name, cn, date = d.get("name"), d.get("name_cn"), d.get("date")
            infobox = d.get("infobox")
            al = dump_aliases(infobox)
            ids = set()
            for nm in (name, cn):
                k = simp(nm)
                if k and k in keymap:
                    ids.update(keymap[k])
            if not ids:
                continue
            for tid in ids:
                cur = upd.setdefault(tid, {"cn": None, "date": date, "jp": name, "al": set()})
                if cn and not cur["cn"]:
                    cur["cn"] = cn
                for a in al:
                    if a:
                        cur["al"].add(a)
    print("dump 扫描 %d 行, 命中条目 %d, %.0fs" % (n, len(upd), time.time() - t0), flush=True)

    target = {r[0]: r for r in rows}
    hit_cn = hit_alias = 0
    conn.execute("BEGIN IMMEDIATE")
    for tid, info in upd.items():
        r = target[tid]
        sets, args = [], []
        if info["cn"] and not (r[3] or r[4]):
            sets.append("title_zh=?"); args.append(info["cn"])
            sets.append("title_zh_s=?"); args.append(info["cn"])
            hit_cn += 1
        if not r[6] and info["jp"]:
            sets.append("title_jp=?"); args.append(info["jp"])
        if (r[7] is None or r[7] == 0) and info["date"]:
            y = str(info["date"])[:4]
            if y.isdigit():
                sets.append("year=?"); args.append(int(y))
        # 别名合并
        exist = []
        if r[5]:
            try:
                v = json.loads(r[5])
                exist = [str(x) for x in v] if isinstance(v, list) else [str(v)]
            except Exception:
                exist = [str(r[5])]
        newal = [a for a in info["al"] if a and a not in exist]
        if newal:
            allal = (exist + newal)[:30]
            sets.append("zb_aliases=?"); args.append(json.dumps(allal, ensure_ascii=False))
            hit_alias += 1
        if sets:
            args.append(tid)
            conn.execute("UPDATE titles SET %s WHERE id=?" % ",".join(sets), args)
    conn.execute("COMMIT")
    print("[done] 补中文名 %d 条, 补别名 %d 条, %.0fs" % (hit_cn, hit_alias, time.time() - t0), flush=True)
    conn.close()


if __name__ == "__main__":
    main()
