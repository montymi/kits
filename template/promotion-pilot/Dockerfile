# Staging only: reuse the actual Kits reference application and pinned dependency lock.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY template/app/backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --no-compile --require-hashes -r requirements.txt
COPY authkit/ ./authkit/
RUN pip install --no-cache-dir --no-compile --no-deps --force-reinstall ./authkit
COPY template/app/backend/ ./backend/
RUN pip install --no-cache-dir --no-compile --no-deps ./backend
COPY template/promotion-pilot/pilot.py ./pilot.py
RUN useradd --create-home app && mkdir -p /data && chown app /data
USER app
ENV APP_DB=/data/pilot.db PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn pilot:app --host 0.0.0.0 --port ${PORT}"]
