FROM node:22-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
  && rm -rf /var/lib/apt/lists/*

RUN npm install -g opencode-ai@latest

WORKDIR /workspace
EXPOSE 4096

CMD ["sh", "-c", "exec opencode serve --hostname 0.0.0.0 --port ${OPENCODE_PORT:-4096}"]
