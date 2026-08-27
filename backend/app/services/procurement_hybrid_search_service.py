from __future__ import annotations

import json
import re
from typing import Any

from app.config import settings
from app.services.procurement_graph_client import ProcurementGraphClient, ProcurementGraphError


class ProcurementSearchError(RuntimeError):
    pass


def build_fulltext_query(text: str) -> str:
    tokens = re.findall(r"[0-9A-Za-z가-힣][0-9A-Za-z가-힣._-]+", text or "")
    unique: list[str] = []
    for token in tokens:
        cleaned = token.replace("\\", "").replace('"', "").strip(".-_")
        if len(cleaned) >= 2 and cleaned not in unique:
            unique.append(cleaned)
    return " OR ".join(f'"{token}"' for token in unique[:12])


def reciprocal_rank_fusion(
    vector_rows: list[dict[str, Any]],
    lexical_rows: list[dict[str, Any]],
    *,
    limit: int,
    rank_constant: int = 60,
) -> list[dict[str, Any]]:
    fused: dict[str, dict[str, Any]] = {}
    for source, rows in (("vector", vector_rows), ("lexical", lexical_rows)):
        for rank, row in enumerate(rows, start=1):
            key = str(row.get("bid_key") or "")
            if not key:
                continue
            target = fused.setdefault(
                key,
                {
                    "bid_key": key,
                    "bid_notice_no": row.get("bid_notice_no"),
                    "title": row.get("title") or "",
                    "business_type": row.get("business_type"),
                    "is_it": bool(row.get("is_it")),
                    "it_category": row.get("it_category"),
                    "it_categories": row.get("it_categories") or [],
                    "notice_date": row.get("notice_date"),
                    "agency_name": row.get("agency_name"),
                    "vector_score": 0.0,
                    "lexical_score": 0.0,
                    "fusion_score": 0.0,
                    "reranker_score": None,
                    "final_score": 0.0,
                },
            )
            for field in (
                "bid_notice_no",
                "title",
                "business_type",
                "is_it",
                "it_category",
                "it_categories",
                "notice_date",
                "agency_name",
            ):
                if not target.get(field) and row.get(field):
                    target[field] = row[field]
            target[f"{source}_score"] = max(
                float(target[f"{source}_score"] or 0.0),
                float(row.get("score") or 0.0),
            )
            target["fusion_score"] += 1.0 / (rank_constant + rank)

    ranked = sorted(fused.values(), key=lambda item: item["fusion_score"], reverse=True)
    maximum = max((item["fusion_score"] for item in ranked), default=1.0)
    for item in ranked:
        item["fusion_score"] = round(item["fusion_score"] / maximum, 6)
        item["final_score"] = item["fusion_score"]
    return ranked[: max(limit, 1)]


def parse_reranker_scores(raw_text: str, valid_ids: set[str]) -> dict[str, float]:
    text = (raw_text or "").strip()
    if "```" in text:
        blocks = re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
        if blocks:
            text = blocks[0].strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return {}
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
    rows = data.get("scores", data) if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return {}
    scores: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("id") or row.get("bid_key") or "")
        if key not in valid_ids:
            continue
        try:
            score = float(row.get("score"))
        except (TypeError, ValueError):
            continue
        if score > 1.0:
            score /= 100.0
        scores[key] = min(1.0, max(0.0, score))
    return scores


class ProcurementHybridSearchService:
    def __init__(self, graph: ProcurementGraphClient):
        self.graph = graph

    def search(
        self,
        query: str,
        *,
        start_year: int,
        end_year: int,
        business_types: list[str],
        it_only: bool = False,
        it_categories: list[str] | None = None,
        limit: int,
        use_reranker: bool = True,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        candidate_limit = max(limit * 4, settings.procurement_reranker_candidates, 20)
        params = {
            "start_date": f"{start_year:04d}-01-01",
            "end_date": f"{end_year:04d}-12-31",
            "business_types": business_types,
            "it_only": it_only,
            "it_categories": it_categories or [],
            "candidate_limit": candidate_limit,
        }
        vector_rows: list[dict[str, Any]] = []
        lexical_rows: list[dict[str, Any]] = []
        warnings: list[str] = []

        try:
            from app.services.ollama_service import embed_with_ollama

            embeddings = embed_with_ollama(
                [query],
                model=settings.procurement_embedding_model,
            )
            if not embeddings or len(embeddings[0]) != 1024:
                raise ProcurementSearchError("공공조달 질문 임베딩이 1,024차원이 아닙니다.")
            vector_rows = self.graph.run(
                """
                CALL db.index.vector.queryNodes($index_name, $candidate_limit, $embedding)
                YIELD node, score
                WHERE node.business_type IN $business_types
                  AND (NOT $it_only OR coalesce(node.is_it, false))
                  AND (size($it_categories) = 0 OR any(category IN coalesce(node.it_categories, []) WHERE category IN $it_categories))
                  AND node.notice_date IS NOT NULL
                  AND left(toString(node.notice_date), 10) >= $start_date
                  AND left(toString(node.notice_date), 10) <= $end_date
                OPTIONAL MATCH (agency:Agency)-[:ISSUED|DEMANDED]->(node)
                RETURN node.bid_key AS bid_key,
                       node.bid_notice_no AS bid_notice_no,
                       node.title AS title,
                       node.business_type AS business_type,
                       coalesce(node.is_it, false) AS is_it,
                       node.it_category AS it_category,
                       coalesce(node.it_categories, []) AS it_categories,
                       toString(node.notice_date) AS notice_date,
                       head(collect(DISTINCT agency.name)) AS agency_name,
                       score AS score
                ORDER BY score DESC
                LIMIT $candidate_limit
                """,
                {
                    **params,
                    "index_name": settings.procurement_vector_index_name,
                    "embedding": embeddings[0],
                },
            )
        except (ProcurementGraphError, ProcurementSearchError, RuntimeError) as exc:
            warnings.append(f"벡터 검색 제외: {exc}")

        fulltext_query = build_fulltext_query(query)
        if fulltext_query:
            try:
                lexical_rows = self.graph.run(
                    """
                    CALL db.index.fulltext.queryNodes($index_name, $fulltext_query, {limit: $candidate_limit})
                    YIELD node, score
                    WHERE node:BidNotice
                      AND node.business_type IN $business_types
                      AND (NOT $it_only OR coalesce(node.is_it, false))
                      AND (size($it_categories) = 0 OR any(category IN coalesce(node.it_categories, []) WHERE category IN $it_categories))
                      AND node.notice_date IS NOT NULL
                      AND left(toString(node.notice_date), 10) >= $start_date
                      AND left(toString(node.notice_date), 10) <= $end_date
                    OPTIONAL MATCH (agency:Agency)-[:ISSUED|DEMANDED]->(node)
                    RETURN node.bid_key AS bid_key,
                           node.bid_notice_no AS bid_notice_no,
                           node.title AS title,
                           node.business_type AS business_type,
                           coalesce(node.is_it, false) AS is_it,
                           node.it_category AS it_category,
                           coalesce(node.it_categories, []) AS it_categories,
                           toString(node.notice_date) AS notice_date,
                           head(collect(DISTINCT agency.name)) AS agency_name,
                           score AS score
                    ORDER BY score DESC
                    LIMIT $candidate_limit
                    """,
                    {
                        **params,
                        "index_name": settings.procurement_fulltext_index_name,
                        "fulltext_query": fulltext_query,
                    },
                )
            except ProcurementGraphError as exc:
                warnings.append(f"키워드 검색 제외: {exc}")

        hits = reciprocal_rank_fusion(
            vector_rows,
            lexical_rows,
            limit=max(limit, settings.procurement_reranker_candidates),
        )
        reranker_used = False
        reranker_status = "not_requested"
        reranker_reason = "유사도 재정렬을 요청하지 않았습니다."
        if not use_reranker:
            pass
        elif not settings.procurement_reranker_enabled:
            reranker_status = "disabled"
            reranker_reason = "Reranker 설정이 비활성화되어 있습니다."
        elif not hits:
            reranker_status = "no_candidates"
            reranker_reason = "재정렬할 유사사업 검색 후보가 없습니다."
        else:
            reranker_status = "running"
            reranker_reason = ""
            try:
                scores = self._rerank(query, hits[: settings.procurement_reranker_candidates])
                if scores:
                    reranker_used = True
                    reranker_status = "applied"
                    reranker_reason = ""
                    for hit in hits:
                        score = scores.get(hit["bid_key"])
                        if score is not None:
                            hit["reranker_score"] = round(score, 6)
                            hit["final_score"] = round(
                                0.35 * hit["fusion_score"] + 0.65 * score,
                                6,
                            )
                    hits.sort(key=lambda item: item["final_score"], reverse=True)
                else:
                    reranker_status = "no_scores"
                    reranker_reason = "Reranker가 유효한 점수를 반환하지 않았습니다."
            except Exception as exc:
                reranker_status = "error"
                reranker_reason = str(exc)
                warnings.append(f"Reranker 제외: {exc}")

        return hits[:limit], {
            "vector_candidates": len(vector_rows),
            "lexical_candidates": len(lexical_rows),
            "fusion": "reciprocal_rank_fusion",
            "reranker_used": reranker_used,
            "reranker_status": reranker_status,
            "reranker_reason": reranker_reason,
            "reranker_model": settings.procurement_reranker_model,
            "warnings": warnings,
        }

    @staticmethod
    def _rerank(query: str, hits: list[dict[str, Any]]) -> dict[str, float]:
        import httpx

        candidates = [
            {
                "id": hit["bid_key"],
                "text": "\n".join(
                    [
                        f"사업명: {hit.get('title') or ''}",
                        f"기관: {hit.get('agency_name') or ''}",
                        f"업무유형: {hit.get('business_type') or ''}",
                        f"IT분야: {', '.join(hit.get('it_categories') or [])}",
                    ]
                ),
            }
            for hit in hits
        ]
        payload = {
            "query": query,
            "candidates": candidates,
        }
        url = f"{settings.procurement_reranker_base_url.rstrip('/')}/rerank"
        with httpx.Client(timeout=settings.procurement_reranker_timeout_seconds) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()
        return parse_reranker_scores(
            json.dumps(response.json(), ensure_ascii=False),
            {hit["bid_key"] for hit in hits},
        )
