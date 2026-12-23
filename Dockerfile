# FramaFlux Studio (server) - the same app locally or on framaflux.ro.
# Multi-stage is not needed: the frontend is static and the backend is Python.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# FFmpeg/ffprobe are the video engine (render, probe, subtitles via libass).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -e ".[studio,beats]"

# State and media are volumes; the image itself stays small.
RUN mkdir -p /app/studio_data /app/media
ENV FRAMAFLUX_STUDIO_DATA=/app/studio_data

EXPOSE 8765

# Cloud mode (accounts + render queue) is the deployment default; override
# FRAMAFLUX_STUDIO_MODE=local for a single-user server.
ENV FRAMAFLUX_STUDIO_MODE=cloud

CMD ["framaflux", "studio", "--host", "0.0.0.0", "--no-open"]
