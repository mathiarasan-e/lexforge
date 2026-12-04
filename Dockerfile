# Cloud Run image for LexForge (Flask prototype).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 1000 appuser

COPY app.py ./
COPY lexforge ./lexforge
COPY data ./data
COPY static ./static

RUN chown -R appuser:appuser /app
USER appuser

EXPOSE 8080

# app.py reads PORT (Cloud Run injects it) and binds 0.0.0.0.
CMD ["python", "app.py"]
