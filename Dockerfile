FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg nodejs ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY static/ ./static/
COPY run.py .
RUN mkdir -p /app/secrets

ENV HOST=0.0.0.0 \
    PORT=8000 \
    WORK_DIR=/app/work \
    PYTHONUNBUFFERED=1

RUN mkdir -p /app/work

EXPOSE 8000

CMD ["python", "run.py"]
