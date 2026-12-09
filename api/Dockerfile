FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && apt-get clean && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api/app ./app
COPY api/fonts ./fonts
COPY config /config
ENV DEFAULTS_FILE=/config/defaults.yaml PYTHONUNBUFFERED=1
RUN useradd -m sefo && mkdir -p /data && chown sefo /data
USER sefo
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
