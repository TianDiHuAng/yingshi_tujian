# -*- coding: utf-8 -*-
"""影视图鉴 API 服务（FastAPI）"""
import os
import sqlite3
from typing import Optional, List

from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from config import DB_PATH, IMG_BASE, ROOT

app = FastAPI(title="影视图鉴 API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

IMG_SIZES = {"poster": "w342", "poster_l": "w500", "backdrop": "w780", "profile": "w185", "original": "original"}


def conn():
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def img(path, kind="poster"):
    if not path:
        return None
    return IMG_BASE + IMG_SIZES.get(kind, "w342") + path


def row2dict(r):
    return {k: r[k] for k in r.keys()}


# ---------------- 统计 ----------------
@app.get("/api/stats")
def stats():
    c = conn()
    r = c.execute("""
        SELECT COUNT(*) total,
               SUM(category='电影') movies,
               SUM(category='电视剧') tvs,
               SUM(category='动漫动画') animes,
               SUM(origin_country LIKE '%CN%' OR origin_country LIKE '%HK%' OR origin_country LIKE '%TW%') chinese
        FROM titles
    """).fetchone()
    persons = c.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
    credits = c.execute("SELECT COUNT(*) FROM credits").fetchone()[0]
    years = c.execute("SELECT MIN(year),MAX(year) FROM titles WHERE year IS NOT NULL").fetchone()
    c.close()
    return {"total": r["total"], "movies": r["movies"] or 0, "tvs": r["tvs"] or 0,
            "animes": r["animes"] or 0, "chinese": r["chinese"] or 0,
            "persons": persons, "credits": credits,
            "year_min": years[0], "year_max": years[1]}


# ---------------- 筛选项 ----------------
@app.get("/api/filters")
def filters():
    c = conn()
    genres = c.execute("""
        SELECT g.id, g.name_cn, COUNT(tg.title_id) cnt
        FROM genres g LEFT JOIN title_genres tg ON tg.genre_id=g.id
        GROUP BY g.id HAVING cnt>0 ORDER BY cnt DESC
    """).fetchall()
    countries = c.execute("""
        SELECT country_name, COUNT(*) cnt FROM titles
        WHERE country_name IS NOT NULL AND country_name<>''
        GROUP BY country_name ORDER BY cnt DESC LIMIT 60
    """).fetchall()
    years = c.execute("SELECT MIN(year),MAX(year) FROM titles WHERE year IS NOT NULL").fetchone()
    c.close()
    return {
        "genres": [{"id": g["id"], "name": g["name_cn"], "count": g["cnt"]} for g in genres],
        "countries": [{"name": x["country_name"], "count": x["cnt"]} for x in countries],
        "year_min": years[0] or 1900, "year_max": years[1] or 2026,
    }


# ---------------- 作品列表 ----------------
@app.get("/api/titles")
def titles(
    category: Optional[str] = None,
    genre: Optional[str] = None,
    country: Optional[str] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    min_rating: Optional[float] = None,
    max_rating: Optional[float] = None,
    media_type: Optional[str] = None,
    person_id: Optional[int] = None,
    role: Optional[str] = None,
    keyword: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = "popularity",
    page: int = 1,
    size: int = 40,
):
    c = conn()
    where, args = ["1=1"], []

    if category:
        where.append("t.category=?"); args.append(category)
    if media_type:
        where.append("t.media_type=?"); args.append(media_type)
    if country:
        where.append("t.country_name LIKE ?"); args.append(f"%{country}%")
    if year_from:
        where.append("t.year>=?"); args.append(year_from)
    if year_to:
        where.append("t.year<=?"); args.append(year_to)
    if min_rating is not None:
        where.append("t.vote_average>=?"); args.append(min_rating)
    if max_rating is not None:
        where.append("t.vote_average<=?"); args.append(max_rating)
    if genre:
        where.append("""t.id IN (SELECT tg.title_id FROM title_genres tg
                       JOIN genres g ON g.id=tg.genre_id WHERE g.name_cn=?)""")
        args.append(genre)
    if keyword:
        where.append("t.id IN (SELECT tk.title_id FROM title_keywords tk JOIN keywords k ON k.id=tk.keyword_id WHERE k.name LIKE ?)")
        args.append(f"%{keyword}%")
    if person_id:
        sql = "t.id IN (SELECT title_id FROM credits WHERE person_id=?"
        params = [person_id]
        if role:
            sql += " AND role_type=?"; params.append(role)
        sql += ")"
        where.append(sql); args.extend(params)
    if q:
        where.append("(t.title LIKE ? OR t.original_title LIKE ? OR t.tags LIKE ?)")
        args.extend([f"%{q}%", f"%{q}%", f"%{q}%"])

    order = {
        "popularity": "t.popularity DESC",
        "rating": "CASE WHEN t.vote_count>=50 THEN 0 ELSE 1 END, t.vote_average DESC, t.vote_count DESC",
        "year_desc": "t.year DESC",
        "year_asc": "t.year ASC",
        "vote_count": "t.vote_count DESC",
    }.get(sort, "t.popularity DESC")

    wsql = " AND ".join(where)
    total = c.execute(f"SELECT COUNT(*) FROM titles t WHERE {wsql}", args).fetchone()[0]
    rows = c.execute(f"""
        SELECT t.id,t.title,t.original_title,t.year,t.country_name,t.vote_average,
               t.vote_count,t.poster_path,t.category,t.media_type,t.tags,t.popularity,
               t.episode_count,t.season_count
        FROM titles t WHERE {wsql}
        ORDER BY {order}
        LIMIT ? OFFSET ?
    """, args + [size, (page - 1) * size]).fetchall()
    c.close()

    items = []
    for r in rows:
        d = row2dict(r)
        d["poster"] = img(d["poster_path"])
        d.pop("poster_path", None)
        items.append(d)
    return {"total": total, "page": page, "size": size,
            "pages": (total + size - 1) // size, "items": items}


# ---------------- 作品详情 ----------------
@app.get("/api/title/{title_id}")
def title_detail(title_id: int):
    c = conn()
    r = c.execute("SELECT * FROM titles WHERE id=?", (title_id,)).fetchone()
    if not r:
        c.close()
        raise HTTPException(404, "not found")
    d = row2dict(r)
    d["poster"] = img(d["poster_path"])
    d["backdrop"] = img(d["backdrop_path"], "backdrop")

    d["genres"] = [x[0] for x in c.execute("""
        SELECT g.name_cn FROM title_genres tg JOIN genres g ON g.id=tg.genre_id
        WHERE tg.title_id=? ORDER BY g.name_cn""", (title_id,)).fetchall()]

    d["cast"] = [dict(x) for x in c.execute("""
        SELECT p.id person_id, p.name, p.gender, p.profile_path, cr.character, cr.role_type, cr.cast_order
        FROM credits cr JOIN persons p ON p.id=cr.person_id
        WHERE cr.title_id=? AND cr.role_type IN ('actor','voice_actor')
        ORDER BY cr.cast_order IS NULL, cr.cast_order LIMIT 30""", (title_id,)).fetchall()]

    d["crew"] = [dict(x) for x in c.execute("""
        SELECT p.id person_id, p.name, cr.role_type, cr.job, cr.department
        FROM credits cr JOIN persons p ON p.id=cr.person_id
        WHERE cr.title_id=? AND cr.role_type IN ('director','writer','author','producer')
        ORDER BY CASE cr.role_type WHEN 'director' THEN 1 WHEN 'writer' THEN 2
                 WHEN 'author' THEN 3 ELSE 4 END""", (title_id,)).fetchall()]

    for x in d["cast"] + d["crew"]:
        x["profile"] = img(x.get("profile_path"), "profile")

    d["seasons"] = [dict(x) for x in c.execute("""
        SELECT season_number,name,air_date,episode_count,overview FROM seasons
        WHERE title_id=? ORDER BY season_number""", (title_id,)).fetchall()]

    d["keywords"] = [x[0] for x in c.execute("""
        SELECT k.name FROM title_keywords tk JOIN keywords k ON k.id=tk.keyword_id
        WHERE tk.title_id=? LIMIT 30""", (title_id,)).fetchall()]
    c.close()
    return d


# ---------------- 人物 ----------------
@app.get("/api/person/{person_id}")
def person_detail(person_id: int):
    c = conn()
    p = c.execute("SELECT * FROM persons WHERE id=?", (person_id,)).fetchone()
    if not p:
        c.close()
        raise HTTPException(404, "not found")
    d = row2dict(p)
    d["profile"] = img(d["profile_path"], "profile")

    works = c.execute("""
        SELECT DISTINCT t.id,t.title,t.year,t.category,t.vote_average,t.poster_path,
               cr.role_type,cr.character,cr.job
        FROM credits cr JOIN titles t ON t.id=cr.title_id
        WHERE cr.person_id=?
        ORDER BY t.year DESC, t.popularity DESC LIMIT 300""", (person_id,)).fetchall()
    out = []
    for w in works:
        x = dict(w)
        x["poster"] = img(x["poster_path"])
        x.pop("poster_path", None)
        out.append(x)
    d["works"] = out
    d["stats"] = {}
    for r in c.execute("SELECT role_type,COUNT(DISTINCT title_id) n FROM credits WHERE person_id=? GROUP BY role_type", (person_id,)):
        d["stats"][r["role_type"]] = r["n"]
    c.close()
    return d


# ---------------- 人物搜索 ----------------
@app.get("/api/persons")
def search_persons(q: str = "", role: Optional[str] = None, limit: int = 20):
    c = conn()
    where, args = ["p.name LIKE ?"], [f"%{q}%"]
    if role:
        where.append("EXISTS(SELECT 1 FROM credits cr WHERE cr.person_id=p.id AND cr.role_type=?)")
        args.append(role)
    rows = c.execute(f"""
        SELECT p.id,p.name,p.gender,p.profile_path,p.department,
               (SELECT COUNT(DISTINCT title_id) FROM credits WHERE person_id=p.id) works
        FROM persons p WHERE {' AND '.join(where)}
        ORDER BY works DESC LIMIT ?""", args + [limit]).fetchall()
    c.close()
    out = []
    for r in rows:
        d = row2dict(r); d["profile"] = img(d["profile_path"], "profile")
        d.pop("profile_path", None); out.append(d)
    return {"items": out}


# ---------------- 静态前端 ----------------
WEB_DIR = os.path.join(ROOT, "web")
if os.path.isdir(WEB_DIR):
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(WEB_DIR, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8777)
