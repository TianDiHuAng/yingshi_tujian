# -*- coding: utf-8 -*-
"""豆瓣链路速率实测（修正 target 包装与 id 解析）"""
import re, time
import requests

UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1')
S = requests.Session()
S.headers.update({'User-Agent': UA, 'Accept': 'application/json',
                  'Referer': 'https://m.douban.com/', 'Accept-Language': 'zh-CN,zh;q=0.9'})

Q = ['亮剑', '潜伏', '大宅门', '士兵突击', '闯关东', '暗算', '战长沙', '父母爱情', '功勋', '山海情']
ok = risk = 0
tt = 0.0

for q in Q:
    t0 = time.time()
    try:
        r = S.get('https://m.douban.com/rexxar/api/v2/search/subjects',
                  params={'q': q, 'count': 8}, timeout=15)
        subs = (r.json() or {}).get('subjects') or {}
        items = []
        for v in subs.values():
            if isinstance(v, list):
                items.extend(v)
        if not items:
            print(q, '无命中'); continue
        tgt = items[0].get('target') or items[0]
        raw = f"{tgt.get('id')} {tgt.get('uri')}"
        m = re.search(r'(\d{5,})', raw)
        did = m.group(1) if m else str(tgt.get('id'))
        time.sleep(1.0)
        d = S.get(f'https://m.douban.com/rexxar/api/v2/movie/{did}', timeout=15)
        if d.status_code == 200:
            dd = d.json() or {}
            ok += 1
            el = time.time() - t0
            tt += el
            print(f'{q} OK id={did} intro={len(dd.get("intro") or "")} 耗时{el:.1f}s 均{tt/ok:.2f}s')
        else:
            risk += 1
            print(f'{q} st={d.status_code} id={did} RISK')
    except Exception as e:
        risk += 1
        print(f'{q} ERR {type(e).__name__}: {str(e)[:60]}')
    time.sleep(1.2)

print(f'\nOK={ok} RISK={risk} 均耗={tt/max(ok,1):.2f}s/条 9127条约{tt/max(ok,1)*9127/3600:.1f}小时')
