FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# OCR engine called by pytesseract. English comes with tesseract-ocr;
# tesseract-ocr-ind adds the Indonesian data (the default OCR_LANGS is ind+eng).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ind \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first: this layer is rebuilt only when requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Unprivileged user with a fixed UID, so files in the uploads volume keep the same
# owner across image rebuilds. /app/uploads must exist with this owner before the
# volume is mounted: a new named volume copies its ownership from the image.
RUN useradd --uid 1000 --create-home app \
    && mkdir uploads \
    && chown app:app uploads

COPY . .

# A Windows checkout can turn the script into CRLF, which breaks its shebang.
RUN sed -i 's/\r$//' docker-entrypoint.sh \
    && chmod +x docker-entrypoint.sh

USER app

EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
