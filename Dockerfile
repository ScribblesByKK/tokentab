# Stage 1: Build React dashboard and grab the static ccusage binary (no Node in final image)
FROM node:26-slim AS builder
WORKDIR /build

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src
COPY public ./public
RUN npm run build

# Fetch standalone ccusage static binary for the current architecture
ARG CCUSAGE_VERSION=20.1.4
RUN npm install --prefix /tmp/ccu --no-save ccusage@${CCUSAGE_VERSION} \
    && cp /tmp/ccu/node_modules/@ccusage/ccusage-linux-*/bin/ccusage /tmp/ccusage-bin \
    && chmod +x /tmp/ccusage-bin

# Stage 2: Minimal runtime (Python stdlib + openssh-client + git + static ccusage binary)
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-client git ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=builder /tmp/ccusage-bin /usr/local/bin/ccusage
COPY --from=builder /build/dist ./dist
COPY collect.py usage_index.py server.py config.example.json ./
RUN cp config.example.json config.json

# Runs unprivileged; docker-compose.yml overrides the UID/GID to match the host user that owns ~/.ssh.
RUN mkdir -p /app/cache /app/data /home/app && chown -R 1000:1000 /app/cache /app/data /home/app
USER 1000:1000

ENV HOME=/home/app \
    BIND_HOST=127.0.0.1 \
    PORT=8791 \
    CACHE_DIR=/app/cache \
    PUBLIC_DATA_PATH=/app/data/data.json \
    DIST_DATA_PATH=/app/data/data.json \
    CONFIG_PATH=/app/config.json \
    REFRESH_HOUR=6 \
    REFRESH_ON_START=true \
    CCUSAGE_TELEMETRY_DISABLED=1

EXPOSE 8791
VOLUME ["/app/cache", "/app/data"]

CMD ["python3", "/app/server.py"]
