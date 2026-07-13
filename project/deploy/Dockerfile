# ============================================================================
# VonishAgent app-backend image — Tokyo cloud deploy (owner-first, single-user)
# ============================================================================
# Build context is the snapshot's backend/ directory. Frontend is served
# separately by Caddy from a prebuilt dist/, so it is NOT in this image.
#
# Deliberately slim: no Node (hollow-search-core disabled), no Playwright/
# Chromium (browser_runtime disabled), no chromadb. See requirements.docker.txt.
# ============================================================================
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MPLBACKEND=Agg

# System libs needed by:
#   - PyMuPDF / Pillow / matplotlib (libjpeg, freetype, etc. mostly bundled in wheels,
#     but a few runtime shared libs help)
#   - lxml (libxml2/libxslt)
#   - curl_cffi (scrapling HTTP tier) needs libssl
# Kept minimal to protect the 3.8G box.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libxml2 \
        libxslt1.1 \
        libjpeg62-turbo \
        libfreetype6 \
        libopenjp2-7 \
        curl \
        git \
        fontconfig \
        fonts-noto-cjk \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*
# git: powers the workspace timeline/checkpoint/diff/history (git_service).
# fonts-noto-cjk + fontconfig: without these, Pillow renders every Chinese
# glyph in PPT/DOCX/chart PNG previews as tofu boxes (the .pptx/.docx files
# themselves are fine — only the in-app preview image is garbled).

WORKDIR /app

# Install Python deps first for layer caching.
COPY requirements.docker.txt /app/requirements.docker.txt
RUN pip install --no-cache-dir -r /app/requirements.docker.txt

# Copy the backend source (build context = backend/ snapshot).
COPY . /app

# Runtime workspace + outputs dirs (bind-mounted from host in compose).
RUN mkdir -p /data/workspaces /data/workspace_cache

EXPOSE 8090

# Container-internal healthcheck hits the app's own /health.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8090/health || exit 1

# Bind 0.0.0.0 inside the container; the host publish is 127.0.0.1:8090 only.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8090"]
