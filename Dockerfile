# Recall production image (spec §21). Same Python as CI and local development (D29).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first: this layer is rebuilt only when requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Only what the app needs at runtime: no tests, evals, scripts or docs.
COPY app ./app
COPY migrations ./migrations

# Never run as root: if the app were ever compromised, the attacker gets an unprivileged user.
RUN useradd --system --no-create-home --uid 10001 recall
USER recall

EXPOSE 8000

# Migrations run before the server starts. If one fails, the container exits, the deploy
# fails, and Render keeps serving the previous version.
#   --proxy-headers + --forwarded-allow-ips: trust Render's proxy for the original scheme/IP
#   --no-access-log: the app writes its own one-line-per-request log (without query strings)
CMD ["sh", "-c", "python -m app.migrate && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
