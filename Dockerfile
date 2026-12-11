FROM node:22-bookworm-slim AS node
FROM python:3.12-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libatomic1 && rm -rf /var/lib/apt/lists/*
RUN node --version
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home app
COPY cloud ./cloud
COPY local-reference ./local-reference
COPY migration-fields.json ./
RUN mkdir /data && chown app:app /data
USER app
ENV DATA_DIR=/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["gunicorn","--bind","0.0.0.0:8080","--workers","1","--threads","4","--timeout","210","--access-logfile","/dev/null","cloud.app:app"]

COPY security ./security
COPY deploy ./deploy
