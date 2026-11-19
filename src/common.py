# -*- coding: utf-8 -*-
"""通用工具：HTTP 会话、限速、断点、DB 写入辅助"""
import time, threading, random, sqlite3, os, sys, json
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DB_PATH

UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "MovieEncyclopedia/1.0 (personal study project)",
]

class RateLimiter:
    """全局限速：每秒最多 n 次"""
    def __init__(self, qps=5.0):
        self.interval = 1.0 / qps
        self.lock = threading.Lock()
        self.next_t = 0.0
    def wait(self):
        with self.lock:
            now = time.time()
            if now < self.next_t:
                time.sleep(self.next_t - now)
                now = self.next_t
            self.next_t = now + self.interval

def make_session(pool=16, retries=3):
    s = requests.Session()
    rt = Retry(total=retries, backoff_factor=0.8, status_forcelist=[429, 500, 502, 503, 504],
               allowed_methods=["GET", "POST"])
    ad = HTTPAdapter(pool_connections=pool, pool_maxsize=pool, max_retries=rt)
    s.mount("https://", ad); s.mount("http://", ad)
    s.headers.update({"User-Agent": UA_POOL[0], "Accept": "application/json"})
    return s

def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=120, isolation_level=None if False else "DEFERRED", check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=120000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    return conn

class _RetryCursor:
    """SQLite 写锁自动重试游标（多进程并发写库时避免 database is locked）"""
    def __init__(self, cur, retries=40, base=0.15):
        self._cur = cur; self._n = retries; self._b = base
    def _run(self, fn, *a, **kw):
        last = None
        for i in range(self._n):
            try:
                return fn(*a, **kw)
            except sqlite3.OperationalError as e:
                if "locked" in str(e) or "busy" in str(e):
                    last = e; time.sleep(min(0.15 * (i + 1), 2.0)); continue
                raise
            except sqlite3.InterfaceError as e:
                raise
        raise last
    def execute(self, *a, **kw): return self._run(self._cur.execute, *a, **kw)
    def executemany(self, *a, **kw): return self._run(self._cur.executemany, *a, **kw)
    def executescript(self, *a, **kw): return self._run(self._cur.executescript, *a, **kw)
    def fetchone(self, *a, **kw): return self._cur.fetchone(*a, **kw)
    def fetchall(self, *a, **kw): return self._cur.fetchall(*a, **kw)
    def fetchmany(self, *a, **kw): return self._cur.fetchmany(*a, **kw)
    def __iter__(self): return iter(self._cur)
    @property
    def lastrowid(self): return self._cur.lastrowid
    @property
    def rowcount(self): return self._cur.rowcount
    @property
    def description(self): return self._cur.description

class RetryConn:
    """带写锁重试的连接包装，接口与 sqlite3.Connection 兼容"""
    def __init__(self, conn, retries=40, base=0.15):
        self._conn = conn; self._n = retries; self._b = base
    def _run(self, fn, *a, **kw):
        last = None
        for i in range(self._n):
            try:
                return fn(*a, **kw)
            except sqlite3.OperationalError as e:
                if "locked" in str(e) or "busy" in str(e):
                    last = e; time.sleep(min(0.15 * (i + 1), 2.0)); continue
                raise
        raise last
    def cursor(self): return _RetryCursor(self._conn.cursor(), self._n, self._b)
    def execute(self, *a, **kw): return _RetryCursor(self._conn.cursor(), self._n, self._b).execute(*a, **kw)
    def executemany(self, *a, **kw): return _RetryCursor(self._conn.cursor(), self._n, self._b).executemany(*a, **kw)
    def executescript(self, *a, **kw): return self._run(self._conn.executescript, *a, **kw)
    def commit(self): return self._run(self._conn.commit)
    def rollback(self):
        try: return self._conn.rollback()
        except Exception: pass
    def close(self):
        try: return self._conn.close()
        except Exception: pass

def get_conn_safe(retries=40):
    return RetryConn(get_conn(), retries)

def progress_get(conn, key):
    r = conn.execute("select page_done, status, item_count from collect_progress where task_key=?", (key,)).fetchone()
    return r if r else (0, "pending", 0)

def progress_set(conn, key, page_done=None, status=None, item_count=None):
    conn.execute(
        "INSERT INTO collect_progress(task_key,page_done,status,item_count,updated_at) VALUES(?,?,?,?,datetime('now','localtime')) "
        "ON CONFLICT(task_key) DO UPDATE SET "
        "page_done=COALESCE(?,page_done), status=COALESCE(?,status), item_count=COALESCE(?,item_count), "
        "updated_at=datetime('now','localtime')",
        (key, page_done or 0, status or "pending", item_count or 0, page_done, status, item_count))
    conn.commit()

def log_fetch(conn, source, task_key, status, items=0, note=""):
    conn.execute("insert into source_fetch_log(source,task_key,status,items,note) values(?,?,?,?,?)",
                 (source, task_key, status, items, note))
