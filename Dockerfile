FROM node:22.19.0-bookworm-slim AS astryx-cli

WORKDIR /build
RUN npm install --global pnpm@10.33.0
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --prod=false

FROM python:3.12-slim-bookworm AS backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/opt/venv/bin:${PATH}"

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates libatomic1 libgcc-s1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m venv /opt/venv

WORKDIR /app

COPY --from=astryx-cli /usr/local/bin/node /usr/local/bin/node
COPY --from=astryx-cli /build/node_modules ./node_modules
COPY package.json ./package.json
RUN node --version
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend ./backend
COPY tests/fixtures/a2ui ./tests/fixtures/a2ui

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
