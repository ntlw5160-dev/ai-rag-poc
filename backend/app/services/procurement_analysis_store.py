from __future__ import annotations

from html import escape
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models import ProcurementAnalysisRun
from app.procurement_analysis_schemas import ProcurementAnalysisResponse


class ProcurementAnalysisStore:
    def __init__(self, db: Session):
        self.db = db

    def save(self, user_id: int, result: ProcurementAnalysisResponse) -> ProcurementAnalysisRun:
        payload = result.model_dump(mode="json")
        payload.pop("analysis_run_id", None)
        row = ProcurementAnalysisRun(
            requested_by=user_id,
            question=result.question,
            question_type=result.question_type.value,
            status="COMPLETED",
            filters_json=result.filters,
            result_json=payload,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def get(self, analysis_run_id: int) -> ProcurementAnalysisRun | None:
        return self.db.get(ProcurementAnalysisRun, analysis_run_id)

    def list(self, *, user_id: int | None, limit: int, offset: int) -> tuple[list[ProcurementAnalysisRun], int]:
        stmt = select(ProcurementAnalysisRun)
        count_stmt = select(func.count()).select_from(ProcurementAnalysisRun)
        if user_id is not None:
            stmt = stmt.where(ProcurementAnalysisRun.requested_by == user_id)
            count_stmt = count_stmt.where(ProcurementAnalysisRun.requested_by == user_id)
        total = int(self.db.scalar(count_stmt) or 0)
        rows = list(
            self.db.scalars(
                stmt.order_by(desc(ProcurementAnalysisRun.created_at)).offset(offset).limit(limit)
            )
        )
        return rows, total


def history_item(row: ProcurementAnalysisRun) -> dict[str, Any]:
    result = row.result_json or {}
    return {
        "analysis_run_id": row.analysis_run_id,
        "question": row.question,
        "question_type": row.question_type,
        "status": row.status,
        "created_at": row.created_at,
        "requested_by": row.requested_by,
        "answer_preview": str(result.get("answer") or "")[:240],
        "evidence_count": len(result.get("evidence") or []),
        "graph_node_count": len(result.get("graph_nodes") or []),
        "similar_bid_count": len(result.get("similar_bids") or []),
    }


def render_report_html(row: ProcurementAnalysisRun) -> str:
    result = row.result_json or {}
    metrics = result.get("metrics") or {}
    rankings = result.get("rankings") or []
    evidence = result.get("evidence") or []
    similar = result.get("similar_bids") or []

    def table(headers: list[str], rows: list[list[Any]]) -> str:
        head = "".join(f"<th>{escape(header)}</th>" for header in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in values) + "</tr>"
            for values in rows
        )
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    metric_table = table(["지표", "값"], [[key, value] for key, value in metrics.items()])
    ranking_table = table(
        ["순위", "대상", "점수", "세부 지표"],
        [[item.get("rank"), item.get("name"), item.get("score"), item.get("metrics")] for item in rankings],
    )
    evidence_table = table(
        ["출처", "제목", "설명", "점수"],
        [[item.get("source_id"), item.get("title"), item.get("description"), item.get("score")] for item in evidence],
    )
    similar_table = table(
        ["공고번호", "사업명", "기관", "업무", "점수"],
        [[item.get("bid_notice_no"), item.get("title"), item.get("agency_name"), item.get("business_type"), item.get("final_score")] for item in similar],
    )
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>공공조달 관계분석 보고서</title>
<style>body{{font-family:Arial,'Malgun Gothic',sans-serif;margin:36px;color:#17211d}}h1,h2{{color:#073b32}}.meta{{color:#68736d}}.answer{{white-space:pre-wrap;background:#f7f6f0;padding:18px;border-left:5px solid #0b5d4b}}table{{border-collapse:collapse;width:100%;margin:12px 0 28px}}th,td{{border:1px solid #ddd8c8;padding:8px;text-align:left;vertical-align:top}}th{{background:#073b32;color:white}}</style>
</head><body><h1>공공조달 관계분석 보고서</h1>
<p class="meta">분석 ID #{row.analysis_run_id} · {escape(str(row.created_at))}</p>
<h2>질문</h2><p>{escape(row.question)}</p>
<h2>분석 요약</h2><div class="answer">{escape(str(result.get('answer') or ''))}</div>
<h2>핵심 지표</h2>{metric_table}<h2>순위</h2>{ranking_table}
<h2>근거 데이터</h2>{evidence_table}<h2>유사 사업</h2>{similar_table}</body></html>"""
