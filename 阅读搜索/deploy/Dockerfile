FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin reader

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY app.py ai_retrieval.py categories.py catalog.py definition_answers.py knowledge_answers.py library.py local_ai.py pdf_text.py timeline.py wsgi.py ./
COPY templates ./templates
COPY static ./static
COPY timeline_guides.tsv ./timeline_guides.tsv

RUN mkdir -p /app/data && chown -R reader:reader /app
USER reader

EXPOSE 8000
CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=1", "--threads=8", "--timeout=240", "--access-logfile=-", "--error-logfile=-", "wsgi:app"]
