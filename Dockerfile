FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Layer 1: install dependencies using a stub package so this layer is cached
COPY pyproject.toml ./
RUN mkdir reviewdesk && touch reviewdesk/__init__.py && pip install .

# Layer 2: real source code
COPY reviewdesk ./reviewdesk
RUN pip install --force-reinstall --no-deps .

RUN useradd --create-home --shell /usr/sbin/nologin app
USER app

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "reviewdesk.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
