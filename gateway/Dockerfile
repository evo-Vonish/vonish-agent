FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# gateway requirements.txt already has fastapi/uvicorn/httpx/python-jose/redis.
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd -u 10002 -m appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/health || exit 1

# app.py main() runs uvicorn on VONISH_GATEWAY_HOST:PORT (compose sets HOST=0.0.0.0).
CMD ["python", "app.py"]
