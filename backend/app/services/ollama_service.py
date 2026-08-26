from __future__ import annotations

import httpx

from app.config import settings


class OllamaError(RuntimeError):
    pass


def generate_with_ollama(prompt: str, system: str | None = None) -> str:
    payload = {
        "model": settings.ollama_model,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {
            "temperature": 0.2,
            "top_p": 0.9,
            "num_predict": settings.ollama_num_predict,
            "num_ctx": settings.ollama_num_ctx,
        },
    }
    if system:
        payload["system"] = system

    url = f"{settings.ollama_base_url.rstrip('/')}/api/generate"
    try:
        with httpx.Client(timeout=settings.ollama_timeout_seconds) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()
    except httpx.ConnectError as exc:
        raise OllamaError(
            f"Ollama 서버에 연결할 수 없습니다. Notebook 2(10.11.11.12)에서 "
            f"'ollama serve'와 'ollama pull {settings.ollama_model}'을 확인하세요."
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaError("Ollama 응답 시간이 초과되었습니다. PDF 길이 또는 모델 상태를 확인하세요.") from exc
    except httpx.HTTPStatusError as exc:
        raise OllamaError(f"Ollama API 오류: HTTP {exc.response.status_code} {exc.response.text}") from exc

    data = response.json()
    text = data.get("response", "").strip()
    if not text:
        raise OllamaError("Ollama 응답이 비어 있습니다.")
    return text

def embed_with_ollama(
    texts: list[str],
    *,
    model: str | None = None,
) -> list[list[float]]:
    if not texts:
        return []
    payload = {
        "model": model or settings.ollama_embedding_model,
        "input": texts,
    }
    url = f"{settings.ollama_base_url.rstrip('/')}/api/embed"
    try:
        with httpx.Client(timeout=settings.ollama_embedding_timeout_seconds) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()
    except httpx.ConnectError as exc:
        raise OllamaError(
            f"Ollama 임베딩 서버에 연결할 수 없습니다. Notebook 2(10.11.11.12)에서 "
            f"'ollama serve'와 'ollama pull {model or settings.ollama_embedding_model}'을 확인하세요."
        ) from exc
    except httpx.TimeoutException as exc:
        raise OllamaError("Ollama 임베딩 응답 시간이 초과되었습니다. 문서 길이 또는 모델 상태를 확인하세요.") from exc
    except httpx.HTTPStatusError as exc:
        raise OllamaError(f"Ollama 임베딩 API 오류: HTTP {exc.response.status_code} {exc.response.text}") from exc

    data = response.json()
    embeddings = data.get("embeddings")
    if embeddings is None and "embedding" in data:
        embeddings = [data["embedding"]]
    if not isinstance(embeddings, list) or len(embeddings) != len(texts):
        raise OllamaError("Ollama 임베딩 응답 형식이 올바르지 않습니다.")
    return embeddings
