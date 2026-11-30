# -*- coding: utf-8 -*-
"""豆瓣接口吞吐/风控边界实测：探索更小间隔下的 risk 率与平均耗时"""
import json, time, random, sys
import requests

UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1')
S = requests.Session()
S.headers.update({'User-Agent': UA, 'Accept': 'application/json',
                  'Referer': 'https://m.douban.com/', 'Accept-Language': 'zh-CN,zh;q=0.9'})

Q = ['突围行动', '大宅门', '士兵突击', '武林外传', '亮剑', '闯关东',
     '潜伏', '暗算', '黎明之前', '我的团长我的团', '战长沙', '父母爱情']

ok = risk = miss = 0
t_sum = 0.0
n_req = 0
GAP_S, GAP_D = 0.9, 1.2   # 激进试验间隔

for i, q in enumerate(Q, 1):
    t0 = time.time()
    try:
        r = S.get('https://m.douban.com/rexxar/api/v2/search/subjects',
                  params={'q': q, 'count': 8, 'start': 0}, timeout=15)
        n_req += 1
        if r.status_code != 200:
            risk += 1; print(f'{i} {q} SEARCH st={r.status_code} RISK'); time.sleep(10); continue
        data = r.json() or {}
        subs = data.get('subjects') or {}
        items = []
        if isinstance(subs, dict):
            for v in subs.values():
                if isinstance(v, list): items.extend(v)
        elif isinstance(subs, list):
            items = subs
        if not items:
            miss += 1; print(f'{i} {q} 无命中'); time.sleep(GAP_S); continue
        tid = items[0].get('id')
        time.sleep(GAP_S)
        d = S.get(f'https://m.douban.com/rexxar/api/v2/movie/{tid}', timeout=15)
        n_req += 1
        if d.status_code != 200:
            risk += 1; print(f'{i} {q} DETAIL st={d.status_code} RISK'); time.sleep(10); continue
        dd = d.json() or {}
        intro = (dd.get('intro') or '')
        el = time.time() - t0
        t_sum += el
        ok += 1
        print(f'{i} {q} OK {el:.1f}s intro={len(intro)} 累计均耗={t_sum/ok:.2f}s/条')
        time.sleep(GAP_D)
    except Exception as e:
        risk += 1
        print(f'{i} {q} ERR {type(e).__name__}: {str(e)[:60]}')
        time.sleep(8)

print(f'\n汇总: ok={ok} risk={risk} miss={miss} 请求={n_req} 均耗={t_sum/max(ok,1):.2f}s/条 预计9127条需{t_sum/max(ok,1)*9127/3600:.1f}小时')
