#!/bin/sh
# Prepare what is missing (every step is safe to repeat), then start the server.
set -e
python -m app.core.seed
if [ ! -f storage/chroma/.ready ]; then
  python -m app.ingestion.indexer --reset
  touch storage/chroma/.ready
fi
python -m app.profiles.approve
# In the background, so the site opens at once; if it fails, each view is built when first opened.
python -m app.rag.insights &
# The hosting provider's proxy passes on the visitor's address, which the daily limit needs.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips "${TRUSTED_PROXY:-*}"
