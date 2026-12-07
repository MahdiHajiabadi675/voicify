FROM python:3.12-slim

# ffmpeg (تبدیل صدا/ویدیو) + curl/unzip (دانلود فونت) + فونت پایه
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl unzip fonts-dejavu-core libraqm0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── فونت فارسی (Vazirmatn — لایسنس MIT، رایگان) ──
# بدون این فونت، متن ویدیو فارسی نمایش داده نمی‌شود.
RUN mkdir -p /app/assets/fonts && \
    curl -fsSL -o /tmp/vazirmatn.zip \
      https://github.com/rastikerdar/vazirmatn/releases/download/v33.003/vazirmatn-v33.003.zip && \
    unzip -o -j /tmp/vazirmatn.zip "*Vazirmatn-Bold.ttf" "*Vazirmatn-Regular.ttf" \
      -d /app/assets/fonts && \
    ls -la /app/assets/fonts && rm -f /tmp/vazirmatn.zip

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data/work /app/assets/music

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PORT=7860

# Hugging Face Spaces (Docker SDK) از پورت 7860 استفاده می‌کند
EXPOSE 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
