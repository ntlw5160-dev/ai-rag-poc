ARG PYTORCH_IMAGE=pytorch/pytorch:2.13.0-cuda13.0-cudnn9-runtime
FROM ${PYTORCH_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_BREAK_SYSTEM_PACKAGES=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/root/.cache/huggingface

WORKDIR /app
RUN python -m pip install --upgrade pip \
    && python -m pip install \
        "fastapi>=0.115.0" \
        "uvicorn[standard]>=0.32.0" \
        "pydantic>=2.10.0" \
        "sentence-transformers>=5.0.0"

COPY backend/app/reranker_main.py /app/reranker_main.py

EXPOSE 8004
CMD ["python", "-m", "uvicorn", "reranker_main:app", "--host", "0.0.0.0", "--port", "8004", "--workers", "1"]
