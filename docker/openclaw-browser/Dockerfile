FROM ghcr.io/openclaw/openclaw:latest

USER root

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       chromium \
       xvfb \
       fonts-liberation \
       ca-certificates \
    && rm -rf /var/lib/apt/lists/*

USER node
