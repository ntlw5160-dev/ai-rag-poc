FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY frontend/requirements.txt /tmp/frontend-requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r /tmp/frontend-requirements.txt

COPY frontend /app/frontend
WORKDIR /app/frontend

EXPOSE 8502
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address", "0.0.0.0", "--server.port", "8502", "--browser.gatherUsageStats", "false"]
