# The website and the API in one container. See docs/DEPLOY.md.
FROM node:26-slim AS website
WORKDIR /site
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
COPY data/ data/
COPY --from=website /site/dist frontend/dist
COPY deploy/start.sh /start.sh
# /app/storage holds the search index: mount a permanent disk there.
CMD ["sh", "/start.sh"]
