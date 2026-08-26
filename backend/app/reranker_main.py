from __future__ import annotations

import os
import threading
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


MODEL_NAME = os.getenv("RERANKER_MODEL", "Qwen/Qwen3-Reranker-0.6B")
MAX_LENGTH = int(os.getenv("RERANKER_MAX_LENGTH", "1024"))
BATCH_SIZE = int(os.getenv("RERANKER_BATCH_SIZE", "2"))

app = FastAPI(title="Qwen3 Reranker Service", version="1.0.0")
_model: Any | None = None
_device = "unknown"
_load_lock = threading.Lock()
_inference_lock = threading.Lock()


class RerankCandidate(BaseModel):
    id: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=12000)


class RerankRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    candidates: list[RerankCandidate] = Field(min_length=1, max_length=50)


def get_model():
    global _model, _device
    if _model is not None:
        return _model
    with _load_lock:
        if _model is not None:
            return _model
        import torch
        from sentence_transformers import CrossEncoder

        _device = "cuda" if torch.cuda.is_available() else "cpu"
        _model = CrossEncoder(MODEL_NAME, max_length=MAX_LENGTH, device=_device)
        return _model


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "loaded": _model is not None,
        "device": _device,
        "max_length": MAX_LENGTH,
        "batch_size": BATCH_SIZE,
    }


@app.post("/rerank")
def rerank(payload: RerankRequest):
    try:
        import torch

        model = get_model()
        pairs = [(payload.query, candidate.text) for candidate in payload.candidates]
        with _inference_lock:
            values = model.predict(
                pairs,
                batch_size=max(1, BATCH_SIZE),
                activation_fn=torch.nn.Sigmoid(),
                show_progress_bar=False,
            )
        return {
            "model": MODEL_NAME,
            "device": _device,
            "scores": [
                {"id": candidate.id, "score": round(float(score), 8)}
                for candidate, score in zip(payload.candidates, values)
            ],
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Reranker 실행 실패: {exc}") from exc
