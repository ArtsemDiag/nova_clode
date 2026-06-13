FROM python:3.12-slim

ARG APP_VERSION=development

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION} \
    DATA_DIR=/app/data \
    HOST=0.0.0.0 \
    PORT=8080 \
    OCR_ENGINE=tesseract \
    OCR_LANG=pol+eng

RUN apt-get update && apt-get install -y --no-install-recommends \
      imagemagick \
      sqlite3 \
      tesseract-ocr \
      tesseract-ocr-eng \
      tesseract-ocr-pol \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend ./backend
COPY frontend ./frontend
COPY ops ./ops
COPY README.md ./README.md

RUN useradd --system --uid 10001 --create-home nova \
    && mkdir -p /app/data /backups \
    && chown -R nova:nogroup /app /backups \
    && chmod +x /app/ops/*.sh

USER nova

EXPOSE 8080
VOLUME ["/app/data", "/backups"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3).read()"]

CMD ["python", "backend/server.py"]
