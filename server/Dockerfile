FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UKRYTIE_DATA_DIR=/var/lib/ukrytie
WORKDIR /srv/ukrytie
RUN groupadd --system ukrytie && useradd --system --gid ukrytie --home /srv/ukrytie ukrytie \
    && mkdir -p /var/lib/ukrytie && chown ukrytie:ukrytie /var/lib/ukrytie
COPY requirements-linux.lock ./
# Bootstrap only from the fixed wheel, then enforce checksums for every runtime dependency.
RUN export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 \
    && python -m pip install --no-index --no-deps \
        'https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl#sha256=5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb' \
    && python -m pip install --require-hashes --only-binary=:all: -r requirements-linux.lock \
    && python -m pip check \
    && python -m pip uninstall -y pip \
    && python -c "from importlib.util import find_spec; assert find_spec('pip') is None"
COPY app/ app/
COPY migrations/ migrations/
COPY alembic.ini .
USER ukrytie
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
