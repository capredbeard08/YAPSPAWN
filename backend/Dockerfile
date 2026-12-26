FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt ./
COPY backend/requirements-media.txt ./
# Engine 3 voice packages (Chatterbox TTS) need CPU torch. Pin the CPU wheels so
# the CUDA libraries are never downloaded. This includes ffmpeg-free voice use;
# the API image is larger now because Chatterbox packages are installed here too.
RUN python -m pip install --no-cache-dir --upgrade pip \
 && python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
      "torch==2.6.0" "torchaudio==2.6.0" \
 && python -m pip install --no-cache-dir -r requirements-media.txt -r requirements.txt
COPY backend/app ./app
COPY web ./web
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
