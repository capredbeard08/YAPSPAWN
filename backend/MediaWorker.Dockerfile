FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core espeak-ng git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements-media.txt ./requirements-media.txt
COPY backend/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip \
 && python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
      "torch==2.6.0" "torchaudio==2.6.0" \
 && python -m pip install --no-cache-dir -r requirements-media.txt -r requirements.txt
COPY backend/app ./app
ENV STICK_VOICE_DIR=/opt/voices
RUN mkdir -p /opt/voices && python -c "from app.engine3 import engine; print('voice:', engine.ensure_voice())" || true
RUN mkdir -p /data/media
VOLUME ["/data/media"]
CMD ["python","-m","app.worker"]
