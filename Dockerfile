# ============================================================
# 影视图鉴 API 服务镜像
#   构建：docker build -t marvis-tv-atlas:1.0 .
#   运行：docker compose up -d      （推荐，见 docker-compose.yml）
# 说明：
#   数据集 data/media.db（约 5.7GB，连 WAL 约 7.2GB）不打入镜像，运行时以 volume 挂载到 /app/data；
#   src/config.py 不入镜像（.dockerignore 已排除），构建时由 config.example.py 生成，
#   密钥通过环境变量注入（TMDB_API_KEY 等）。
# ============================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 先装依赖，利用层缓存
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 代码与前端
COPY src/ ./src/
COPY web/ ./web/

# 配置分离：本地 config.py 不随镜像分发，用模板生成（密钥走环境变量）
RUN cp -n src/config.example.py src/config.py && mkdir -p data logs

WORKDIR /app/src

EXPOSE 8778

# /api/health 未实现，健康检查用 /api/stats
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
  CMD python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8778/api/stats',timeout=4).status==200 else 1)"

CMD ["uvicorn", "api2:app", "--host", "0.0.0.0", "--port", "8778", "--workers", "1", "--log-level", "warning"]
