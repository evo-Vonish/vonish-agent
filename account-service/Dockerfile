FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# curl is only needed for the HEALTHCHECK. argon2-cffi / python-jose ship
# manylinux wheels for cp312 so no build toolchain is required.
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# requirements.txt now includes httpx + redis (admin.py + slowapi need them).
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# non-root; /app/data is the SQLite home (bind-mounted from the host at runtime).
RUN useradd -u 10001 -m appuser && mkdir -p /app/data && chown -R appuser:appuser /app
USER appuser

EXPOSE 8070
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8070/health || exit 1

# main.py's main() runs uvicorn on ACCOUNT_HOST:ACCOUNT_PORT (compose sets HOST=0.0.0.0).
CMD ["python", "main.py"]
