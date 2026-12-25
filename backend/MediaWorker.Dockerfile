FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements-media.txt ./requirements-media.txt
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements-media.txt -r requirements.txt
COPY backend/app ./app
RUN mkdir -p /data/media
VOLUME ["/data/media"]
CMD ["python","-m","app.worker"]
