# The reference app as an app ships it: the backend installed from its hash lock (candidate kits
# copied in as wheels when a release is being tested), and the built frontend beside it.
# Built by scripts/template.sh from an assembled context, never by hand:
#   wheels/            the candidate wheels, if any (the lock then names them as file:///wheels/...)
#   requirements.txt   the lock, with the candidate swapped in
#   backend/           pyproject.toml and reference_app/
#   dist/              the frontend, built against the same kits
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY wheels/ /wheels/
COPY requirements.txt ./requirements.txt
# Every package, the montymi kits included, is pinned with its hash: pip refuses a mismatch.
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY backend/ ./backend/
RUN pip install --no-cache-dir --no-deps ./backend
COPY dist/ ./dist/
ENV APP_FRONTEND_DIST=/app/dist APP_DB=/data/app.db PORT=8000
RUN useradd --create-home app && mkdir -p /data && chown app /data
USER app
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn reference_app.app:app --host 0.0.0.0 --port ${PORT}"]
