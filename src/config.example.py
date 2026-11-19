# -*- coding: utf-8 -*-
"""全局配置"""
import os

# TMDB API（v3 key）
API_KEY = os.environ.get("TMDB_API_KEY", "YOUR_TMDB_API_KEY_HERE")
BASE_URL = "https://api.themoviedb.org/3"
IMG_BASE = "https://image.tmdb.org/t/p/"

# 中文优先，缺失时回落到英文
LANG = "zh-CN"
LANG_FALLBACK = "en-US"

# 路径
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "media.db")
LOG_DIR = os.path.join(ROOT, "logs")

# 采集参数
MAX_WORKERS = 12          # 并发线程
REQ_TIMEOUT = 30
RETRY = 3

# 收录范围：年份区间（含）
YEAR_MIN = 1900
YEAR_MAX = 2026

# 是否采集全球（True=除中国外再采全球热门 TOP N）
GLOBAL_ENABLED = False
GLOBAL_TOP_N = 5000
