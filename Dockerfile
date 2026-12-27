FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

# Exact versions, without the test tools. psycopg is only used when DATABASE_URL points to Postgres.
COPY requirements.lock.txt .
RUN grep -v '^pytest' requirements.lock.txt > runtime.txt \
    && pip install --no-cache-dir -r runtime.txt "psycopg[binary]>=3.2,<4"

COPY src ./src
COPY data ./data
COPY web ./web

# Run as a normal user; only /data (the database) is writable.
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV DATABASE_URL=sqlite:////data/twiggy.db

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s CMD ["python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/healthz')"]
CMD ["sh", "-c", "exec uvicorn twiggy.main:factory --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --timeout-graceful-shutdown 5"]
