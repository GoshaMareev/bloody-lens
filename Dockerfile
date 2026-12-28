FROM python:3.12-slim-trixie AS base
WORKDIR /app

FROM base AS downloads
ARG TARGETARCH
RUN set -eu; case "$TARGETARCH" in \
    arm64) arch=arm64; sha=68a0dd09f4386ee8a39c4120857e015fc94afa1830ca98341bb7a0fb294b2249 ;; \
    amd64) arch=x86_64; sha=0c5e90877eda2a174500dbe02f37b35b0c5e771a7e60919b3eb42cb517fd7e84 ;; \
    *) exit 1 ;; esac; \
    python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/anomalyco/blood/releases/download/v0.0.25/blood-0.0.25-linux-$arch.tar.gz','blood.tgz')"; \
    echo "$sha  blood.tgz" | sha256sum -c -; mkdir /blood; tar xzf blood.tgz -C /blood; rm blood.tgz; \
    find /blood -name blood -type f | head
FROM base AS lens-core
RUN apt-get update && apt-get install -y --no-install-recommends clang libc6-dev && rm -rf /var/lib/apt/lists/*
COPY --from=downloads /blood /opt/blood
RUN find /opt/blood -type f -name blood -exec ln -s {} /usr/local/bin/blood \; && blood --version
WORKDIR /lens
ADD vendor/blood-libs.tar.gz ./
COPY lens/workspace.blood .
COPY lens/search search
RUN cd search && blood build --release search.main -o /app/search
COPY blood /analyzer
RUN cd /analyzer && blood build --release bloody.main -o /app/analyze

FROM node:22-alpine AS lens-ui
WORKDIR /ui
COPY lens/web/package*.json .
RUN npm ci --no-audit --no-fund
COPY lens/web/ ./
RUN npm run build && cp index.html mark.svg dist/

FROM base AS lens
RUN pip install --timeout 120 --retries 6 --no-cache-dir 'psycopg[binary]==3.2.9'
COPY --from=lens-core /app/analyze /app/search /app/
COPY lens/server /app/
COPY --from=lens-ui /ui/dist /app/public
RUN mkdir /data && chown 10001:10001 /data
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8080
CMD ["python","server.py"]
