FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 app

COPY --chown=app:app . .

USER app
EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && python bootstrap_admin.py && exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
