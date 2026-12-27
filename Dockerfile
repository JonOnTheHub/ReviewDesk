FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf

WORKDIR /app

RUN useradd --create-home --shell /usr/sbin/nologin app \
    && mkdir /opt/hf && chown app /opt/hf

# CPU-only PyTorch first, so pip does not pull the much larger GPU build.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu

# Dependencies are installed against a stub package so this layer is cached
COPY pyproject.toml ./
RUN mkdir reviewdesk && touch reviewdesk/__init__.py && pip install ".[ml]"

# Download the model at build time, as the user that will read it.
# Keep the name in step with Settings.embedding_model.
USER app
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
USER root

# Real source code
COPY reviewdesk ./reviewdesk
RUN pip install --force-reinstall --no-deps .

# At run time the model comes from the image only
ENV HF_HUB_OFFLINE=1
USER app

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "reviewdesk.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
