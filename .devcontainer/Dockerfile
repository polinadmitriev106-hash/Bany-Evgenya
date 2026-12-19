FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

# ffmpeg собирает ролики, fonts-dejavu-core: запасной шрифт с кириллицей (как в основном Dockerfile)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
