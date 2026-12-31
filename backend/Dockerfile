FROM python:3.12-slim

WORKDIR /srv/ne-waza

# English speech model, about 40 MB. It is baked into the image so voice works on first start.
ARG VOSK_MODEL_URL=https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
RUN python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/vosk.zip')" "$VOSK_MODEL_URL" \
    && python -m zipfile -e /tmp/vosk.zip models \
    && rm /tmp/vosk.zip \
    && test -d models/vosk-model-small-en-us-0.15

COPY pyproject.toml ./
COPY app ./app
COPY demo ./demo
RUN pip install --no-cache-dir -e .

RUN useradd --uid 10001 --no-create-home app \
    && mkdir /data \
    && chown app:app /data
USER app

EXPOSE 8000
# One worker only: conversations are held in this process's memory.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
