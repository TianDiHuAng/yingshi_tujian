# -*- coding: utf-8 -*-
"""探测多源数据可用性"""
import requests, json, time

UA = {"User-Agent": "MovieEncyclopedia/1.0 (personal study project)"}

def probe(name, fn):
    try:
        r = fn()
        print(f"[OK] {name}: {r}")
    except Exception as e:
        print(f"[FAIL] {name}: {type(e).__name__} {e}")

# 1. Bangumi
def bgm():
    r = requests.get("https://api.bgm.tv/v0/subjects/253", headers=UA, timeout=20)
    d = r.json()
    return f"HTTP {r.status_code} | {d.get('name_cn') or d.get('name')} | rating={d.get('rating',{}).get('score')}"

def bgm_search():
    r = requests.post("https://api.bgm.tv/v0/search/subjects",
                      params={"limit": 5, "offset": 0},
                      json={"keyword": "", "filter": {"type": [2]}},
                      headers=UA, timeout=20)
    d = r.json()
    return f"HTTP {r.status_code} | total={d.get('total')} | first={d.get('data',[{}])[0].get('name_cn')}"

# 2. AniList
def anilist():
    q = """query{Page(page:1,perPage:3){media(type:ANIME,sort:POPULARITY_DESC){
      id title{romaji native} averageScore popularity startDate{year}
      staff(perPage:3){edges{role node{name{full}}}}
      coverImage{extraLarge}}}}"""
    r = requests.post("https://graphql.anilist.co", json={"query": q}, headers=UA, timeout=20)
    d = r.json()
    m = d["data"]["Page"]["media"][0]
    return f"HTTP {r.status_code} | {m['title']['native']} score={m['averageScore']} staff={[e['node']['name']['full'] for e in m['staff']['edges']]}"

# 3. TMDB 全球
def tmdb_global():
    from config import API_KEY, BASE_URL
    r = requests.get(BASE_URL + "/discover/movie", params={
        "api_key": API_KEY, "sort_by": "popularity.desc", "page": 1,
        "with_origin_country": "US", "primary_release_year": 2020}, timeout=20)
    d = r.json()
    return f"HTTP {r.status_code} | total={d.get('total_results')}"

# 4. IMDb 公开数据集
def imdb():
    r = requests.head("https://datasets.imdbws.com/title.basics.tsv.gz", timeout=20, allow_redirects=True)
    size = int(r.headers.get("Content-Length", 0)) / 1024 / 1024
    return f"HTTP {r.status_code} | size={size:.0f}MB"

# 5. 豆瓣
def douban():
    r = requests.get("https://movie.douban.com/j/subject_suggest", params={"q": "霸王别姬"},
                     headers={**UA, "Referer": "https://movie.douban.com/"}, timeout=20)
    return f"HTTP {r.status_code} | {r.text[:120]}"

for n, f in [("Bangumi-详情", bgm), ("Bangumi-搜索", bgm_search), ("AniList", anilist),
             ("TMDB-全球", tmdb_global), ("IMDb-数据集", imdb), ("豆瓣-suggest", douban)]:
    probe(n, f)
    time.sleep(0.5)
