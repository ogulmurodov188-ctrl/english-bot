FROM python:3.12-slim

WORKDIR /app

# Whisper uchun kerakli tizim kutubxonalari
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libsndfile1 && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV MODEL_SIZE=tiny.en
ENV CPU_THREADS=1

CMD ["python", "bot.py"]
