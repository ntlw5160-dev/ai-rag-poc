import os
from pathlib import Path

from dotenv import load_dotenv

# frontend/.env 를 cwd 와 무관하게 로드
_FRONTEND_ROOT = Path(__file__).resolve().parent
load_dotenv(_FRONTEND_ROOT / ".env")

_raw = os.getenv("API_BASE_URL", "http://10.11.11.12:8000").strip()
API_BASE_URL = _raw or "http://10.11.11.12:8000"

# Notebook 3에서 API도 같은 PC에서 띄울 때: .env 에 http://127.0.0.1:8000 사용



