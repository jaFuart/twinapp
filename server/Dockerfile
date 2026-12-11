FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/ukrytie
RUN groupadd --system ukrytie && useradd --system --gid ukrytie --home /srv/ukrytie ukrytie \
    && mkdir -p /var/lib/ukrytie && chown ukrytie:ukrytie /var/lib/ukrytie
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=ukrytie:ukrytie app/ app/
COPY --chown=ukrytie:ukrytie migrations/ migrations/
COPY --chown=ukrytie:ukrytie alembic.ini .
USER ukrytie
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
