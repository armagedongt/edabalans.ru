ARG PYTHON_BASE_IMAGE=python:3.13-slim
FROM ${PYTHON_BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app/backend

RUN addgroup --system app && adduser --system --ingroup app app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/app ./app
COPY backend/scripts ./scripts
COPY backend/data/recipe_catalog ./data/recipe_catalog
COPY docs /app/docs
COPY PROJECT_CONTEXT.md ARCHITECTURE.md /app/
COPY content/masterclass/imported-draft/extracted-2026-08-23.json /app/content/masterclass/imported-draft/extracted-2026-08-23.json
COPY content/masterclass/course/course.json /app/content/masterclass/course/course.json
COPY content/masterclass/course/discussion-intros.json /app/content/masterclass/course/discussion-intros.json
COPY content/masterclass/source-current /app/content/masterclass/source-current
COPY content/masterclass/editorial /app/content/masterclass/editorial
COPY content/masterclass/components /app/content/masterclass/components
COPY content/article-components /app/content/article-components
COPY content/design-workflow/templates/social-contact-buttons/index.html /app/content/design-workflow/templates/social-contact-buttons/index.html
COPY content/calories/course/course.json /app/content/calories/course/course.json
COPY content/blog /app/content/blog
COPY content/public-site /app/content/public-site
COPY content/service-messages /app/content/service-messages
COPY prototypes/private-weather /app/prototypes/private-weather

RUN chmod -R a+rX /app && install -d -o app -g app -m 0700 /var/lib/timeboard /var/lib/masterclass-discussion /var/lib/edabalans/client-diary-shares

USER app

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
