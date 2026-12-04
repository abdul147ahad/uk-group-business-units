# All tooling lives in this image; nothing is installed on the host.
FROM public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_HTTP_TIMEOUT=120 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app/src \
    HF_HOME=/app/data/cache/huggingface

# OCR engine (Apache-2.0). Pages from Companies House are image-only, so every page needs OCR.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "uv==0.12.13"

WORKDIR /app
COPY pyproject.toml uv.lock* ./
ARG UV_GROUPS=""
# Cache mount: downloaded packages are kept between builds, so a lock change re-fetches only what is new.
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ -f uv.lock ]; then uv sync --frozen $UV_GROUPS; else uv sync $UV_GROUPS; fi

# Source is bind-mounted at /app in compose; copied here so the image also runs standalone.
COPY src ./src
COPY config ./config

# Run as an unprivileged user: parsing untrusted documents should not run as root.
RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app

ENTRYPOINT ["python", "-m", "ukunits.cli"]
