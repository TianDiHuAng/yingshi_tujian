import requests, time, json, urllib.parse
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Referer": "https://m.douban.com/",
    "Accept": "application/json",
})
def get(name, u, show=200):
    try:
        r = S.get(u, timeout=30)
        print(f"[{name}] {r.status_code} len={len(r.text)} :: {r.text[:show].replace(chr(10),' ')}")
        return r
    except Exception as e:
        print(f"[{name}] FAIL {str(e)[:100]}")
        return None

q = urllib.parse.quote("霸王别姬")
get("search-subjects", f"https://m.douban.com/rexxar/api/v2/search/subjects?q={q}&type=movie&start=0&count=10")
time.sleep(3)
get("coll-top250", "https://m.douban.com/rexxar/api/v2/subject_collection/movie_top250/items?start=0&count=10")
time.sleep(3)
get("coll-showing", "https://m.douban.com/rexxar/api/v2/subject_collection/movie_showing/items?start=0&count=10")
time.sleep(3)
get("coll-tvhot", "https://m.douban.com/rexxar/api/v2/subject_collection/tv_hot/items?start=0&count=10")
time.sleep(3)
get("movie-recommend", "https://m.douban.com/rexxar/api/v2/movie/recommend?refresh=0&start=0&count=20&selected_categories=%7B%7D&uncollect=false&tags=")
time.sleep(3)
get("tv-recommend", "https://m.douban.com/rexxar/api/v2/tv/recommend?refresh=0&start=0&count=20&selected_categories=%7B%7D&uncollect=false&tags=%E7%83%AD%E9%97%A8")
