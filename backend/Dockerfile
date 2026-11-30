FROM python:3.12-slim-trixie
WORKDIR /app
# Patch libzstd1 to the fixed deb13u1 version (CVE-2026-124851, HIGH). The trixie
# base image ships 1.5.7+dfsg-1 (still vulnerable); the fix 1.5.7+dfsg-1+deb13u1
# is in the Debian 13 security repo. This upgrade keeps .trivyignore at ZERO
# derogations instead of carrying a tracked exception.
RUN apt-get update && apt-get install --no-install-recommends --only-upgrade libzstd1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 appuser
COPY app ./app
COPY alembic.ini .
COPY migrations ./migrations
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
