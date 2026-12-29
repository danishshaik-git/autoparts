# Stage 1: build frontend with pinned lockfile
FROM node:24-slim AS frontend-build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html ./
COPY public ./public
COPY src ./src
# Do not enable VITE_ALLOW_OFFLINE_DEMO in production builds.
RUN npm run build

# Stage 2: Python runtime serving both FastAPI API and built dist/
FROM python:3.14-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIST_DIR=/app/dist

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r ./backend/requirements.txt

COPY backend/alembic.ini ./backend/alembic.ini
COPY backend/alembic ./backend/alembic
COPY backend/app ./backend/app
COPY backend/data ./backend/data
COPY backend/scripts ./backend/scripts
COPY --from=frontend-build /app/dist ./dist

RUN chmod +x ./backend/scripts/start_prod.sh

EXPOSE 8000
CMD ["./backend/scripts/start_prod.sh"]
