FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg fonts-dejavu-core fonts-noto-core ca-certificates tzdata espeak-ng \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 studio \
    && install -d -o studio -g studio /app /data /models \
    && install -o studio -g studio /dev/null /data/.volume
WORKDIR /app
COPY worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=studio:studio worker/ .
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STUDIO_DATA=/data STUDIO_MODELS=/models
USER studio
EXPOSE 3000
CMD ["gunicorn", "--bind", "0.0.0.0:3000", "--workers", "1", "--threads", "4", "--timeout", "180", "studio:create_app()"]
