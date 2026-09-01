from __future__ import annotations

from html import escape
import re
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models import ProcurementAnalysisRun
from app.procurement_analysis_schemas import ProcurementAnalysisResponse


METRIC_LABELS = {
    "bid_notice_no": "공고번호",
    "bid_count": "분석 공고 수",
    "agency_key": "기관명",
    "agency_name": "기관명",
    "it_bid_count": "분석 공고 수",
    "repeat_award_suppliers": "반복 수주업체 수",
    "common_supplier_count": "공통 수주업체 수",
    "similar_bid_count": "유사 공고 수",
    "supplier_count": "참여업체 수",
    "participant_supplier_count": "참여업체 수",
    "maintenance_bid_count": "유지보수 공고 수",
    "supplier_key": "업체명",
    "supplier_name": "업체명",
    "contract_count": "계약 수",
    "winner_count": "수주업체 수",
    "bidder_only_supplier_count": "투찰만 한 업체 수",
    "incumbent_supplier_count": "기존 사업자 수",
    "gds_scope": "네트워크 분석 범위",
}

INTERNAL_TERM_LABELS = {
    "supplier_key": "업체명",
    "supplier_name": "업체명",
    "contract_count": "계약 수",
    "bid_count": "분석 공고 수",
    "agency_key": "기관명",
    "agency_name": "기관명",
    "it_bid_count": "분석 공고 수",
    "repeat_award_suppliers": "반복 수주업체 수",
    "common_supplier_count": "공통 수주업체 수",
    "similar_bid_count": "유사 공고 수",
    "winner_count": "수주업체 수",
    "bidder_only_supplier_count": "투찰만 한 업체 수",
    "supplier_count": "참여업체 수",
    "participant_supplier_count": "참여업체 수",
    "maintenance_bid_count": "유지보수 공고 수",
    "incumbent_supplier_count": "기존 사업자 수",
    "primary_scope": "질문 대상 범위",
    "other_agency_scope": "다른 공공기관 범위",
    "rankings": "순위",
    "top_categories": "주요 사업 분야",
    "top_it_categories": "주요 IT 분야",
    "new_agencies": "신규 거래기관",
    "new_categories": "신규 사업 분야",
    "new_technologies": "신규 기술 분야",
    "category_timeline": "사업 분야 연도별 변화",
    "technology_timeline": "기술 분야 연도별 변화",
    "other_agency_business": "다른 공공기관 수행사업",
    "similar_bids": "유사 사업",
    "project_titles": "관련 사업명",
    "award_count": "수주 건수",
    "win_count": "수주 건수",
    "participation_count": "참여 건수",
    "reranker_status": "유사도 재정렬 상태",
    "reranker_used": "유사도 재정렬 적용 여부",
    "final_score": "종합 유사도",
}

SOURCE_TYPE_LABELS = {
    "BidNotice": "입찰공고",
    "Contract": "계약",
    "Supplier": "업체",
    "Agency": "기관",
    "OrderPlan": "발주계획",
    "Prespec": "사전규격",
    "Category": "사업 분류",
    "Technology": "기술 분야",
    "BusinessType": "업무구분",
    "ITDomain": "IT 세부분야",
    "Region": "지역",
    "Project": "프로젝트",
    "Document": "문서",
    "Chunk": "문서 근거",
}


def _question_top_k(question: str) -> int | None:
    for pattern in (
        r"\btop\s*(\d{1,2})(?!\d)",
        r"상위\s*(\d{1,2})\s*(?:개|곳|개사|위)?",
        r"(\d{1,2})\s*(?:개|곳|개사|위)\s*까지만",
    ):
        match = re.search(pattern, question or "", flags=re.IGNORECASE)
        if match:
            return max(3, min(30, int(match.group(1))))
    return None


def _filter_ranked_supplier_business(
    items: list[dict[str, Any]],
    rankings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    ranked_keys = {str(item.get("key")) for item in rankings if item.get("key")}
    ranked_names = {str(item.get("name")) for item in rankings if item.get("name")}
    if not ranked_keys and not ranked_names:
        return items
    return [
        item
        for item in items
        if (
            item.get("supplier_key") is not None
            and str(item.get("supplier_key")) in ranked_keys
        )
        or str(item.get("supplier_name")) in ranked_names
    ]


def _display_answer(answer: Any) -> str:
    text = str(answer or "")
    text = re.sub(
        r"`\s*final_score\s*[:=]\s*([^`]+)`",
        r"\1",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"`?\bfinal_score\b`?\s*[:=]\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    hidden_parameters = set(INTERNAL_TERM_LABELS) | {
        "business_type_results",
        "evidence",
        "filters",
        "graph_edges",
        "graph_nodes",
        "metrics",
        "question_type",
        "rows",
        "similar_bids",
    }
    for parameter in hidden_parameters:
        text = re.sub(
            rf"\s*\(\s*`?\s*{re.escape(parameter)}\s*`?\s*\)",
            "",
            text,
            flags=re.IGNORECASE,
        )
    text = re.sub(r"\s*\(\s*Similar\s+Bids\s*\)", "", text, flags=re.IGNORECASE)
    for internal_name, korean_name in INTERNAL_TERM_LABELS.items():
        text = re.sub(
            rf"`?\b{re.escape(internal_name)}\b`?",
            korean_name,
            text,
            flags=re.IGNORECASE,
        )
    return text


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

    def delete(self, row: ProcurementAnalysisRun) -> None:
        self.db.delete(row)
        self.db.commit()

    def delete_many(self, rows: list[ProcurementAnalysisRun]) -> int:
        for row in rows:
            self.db.delete(row)
        self.db.commit()
        return len(rows)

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
    metrics = dict(result.get("metrics") or {})
    agency_name = metrics.get("agency_name")
    if not agency_name:
        agency_key = metrics.get("agency_key")
        expected_id = f"Agency:{agency_key}" if agency_key else None
        agency_name = next(
            (
                node.get("name")
                for node in (result.get("graph_nodes") or [])
                if node.get("label") == "Agency"
                and (expected_id is None or node.get("id") == expected_id)
                and node.get("name")
            ),
            None,
        )
    if agency_name:
        metrics["agency_name"] = agency_name
        metrics.pop("agency_key", None)
    supplier_name = metrics.get("supplier_name") or (result.get("filters") or {}).get("supplier_name")
    if not supplier_name:
        supplier_key = metrics.get("supplier_key")
        expected_id = f"Supplier:{supplier_key}" if supplier_key else None
        supplier_name = next(
            (
                node.get("name")
                for node in (result.get("graph_nodes") or [])
                if node.get("label") == "Supplier"
                and (expected_id is None or node.get("id") == expected_id)
                and node.get("name")
            ),
            None,
        )
    if supplier_name:
        metrics["supplier_name"] = supplier_name
        metrics.pop("supplier_key", None)
    rankings = result.get("rankings") or []
    evidence = result.get("evidence") or []
    similar = result.get("similar_bids") or []
    business_type_results = result.get("business_type_results") or {}
    display_top_k = _question_top_k(row.question)
    if display_top_k is not None:
        agency_results = metrics.get("agency_results") or []
        if (
            len(agency_results) > 1
            and metrics.get("target_agency_ranking_mode")
            != "common_suppliers_across_all_agencies"
        ):
            rankings = [
                item
                for agency_result in agency_results
                for item in (agency_result.get("rankings") or [])[:display_top_k]
            ]
        else:
            rankings = rankings[:display_top_k]
        metrics["bidder_only_rankings"] = (
            metrics.get("bidder_only_rankings") or []
        )[:display_top_k]
        similar = similar[:display_top_k]
        metrics["other_agency_business"] = _filter_ranked_supplier_business(
            metrics.get("other_agency_business") or [],
            rankings,
        )
        limited_type_results: dict[str, dict[str, Any]] = {}
        for business_type, section in business_type_results.items():
            section = dict(section or {})
            section_metrics = dict(section.get("metrics") or {})
            section_agency_results = section_metrics.get("agency_results") or []
            if (
                len(section_agency_results) > 1
                and section_metrics.get("target_agency_ranking_mode")
                != "common_suppliers_across_all_agencies"
            ):
                section_rankings = [
                    item
                    for agency_result in section_agency_results
                    for item in (agency_result.get("rankings") or [])[:display_top_k]
                ]
            else:
                section_rankings = (section.get("rankings") or [])[:display_top_k]
            section["rankings"] = section_rankings
            section["similar_bids"] = (section.get("similar_bids") or [])[:display_top_k]
            section_metrics["bidder_only_rankings"] = (
                section_metrics.get("bidder_only_rankings") or []
            )[:display_top_k]
            section_metrics["other_agency_business"] = _filter_ranked_supplier_business(
                section_metrics.get("other_agency_business") or [],
                section_rankings,
            )
            section["metrics"] = section_metrics
            limited_type_results[business_type] = section
        business_type_results = limited_type_results

    def table(headers: list[str], rows: list[list[Any]]) -> str:
        head = "".join(f"<th>{escape(header)}</th>" for header in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in values) + "</tr>"
            for values in rows
        )
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    agency_results = metrics.get("agency_results") or []
    combined_metric_keys = {
        "bid_count",
        "contract_count",
        "participant_supplier_count",
        "repeat_award_suppliers",
    }
    metric_table = table(
        ["지표", "값"],
        [
            [METRIC_LABELS.get(key, "분석 지표"), value]
            for key, value in metrics.items()
            if isinstance(value, (str, int, float, bool))
            and key not in {"target_agency_ranking_mode", "target_agency_ranking_scope"}
            and not (key == "it_bid_count" and "bid_count" in metrics)
            and not (len(agency_results) > 1 and key in combined_metric_keys)
        ],
    )
    agency_metric_table = ""
    if len(agency_results) > 1:
        agency_metric_table = (
            "<h2>기관별 분석 지표</h2>"
            + table(
                ["기관", "분석 공고 수", "계약 수", "참여업체 수", "반복 수주업체 수"],
                [
                    [
                        item.get("agency_name"),
                        item.get("bid_count", 0),
                        item.get("contract_count", 0),
                        item.get("participant_supplier_count", 0),
                        item.get("repeat_award_suppliers", 0),
                    ]
                    for item in agency_results
                ],
            )
        )
    def project_titles(item: dict[str, Any]) -> str:
        detail = item.get("metrics") or {}
        projects = detail.get("projects") or []
        titles = [project.get("title") for project in projects if project and project.get("title")]
        if not titles:
            titles = detail.get("project_titles") or []
        return " · ".join(str(title) for title in list(dict.fromkeys(titles))[:10]) or "-"

    def ranking_html(items: list[dict[str, Any]]) -> str:
        has_common_agencies = any(
            (item.get("metrics") or {}).get("agency_awards") for item in items
        )
        if has_common_agencies:
            return table(
                ["순위", "업체", "기관별 수주 건수", "합계 수주 건수", "수주 사업"],
                [
                    [
                        item.get("rank"),
                        item.get("name"),
                        " · ".join(
                            f"{agency.get('agency_name')}: {agency.get('award_count', 0)}건"
                            for agency in ((item.get("metrics") or {}).get("agency_awards") or [])
                        ),
                        (item.get("metrics") or {}).get("award_count", 0),
                        project_titles(item),
                    ]
                    for item in items
                ],
            )
        has_agency = any((item.get("metrics") or {}).get("agency_name") for item in items)
        headers = ["기관", "순위", "대상", "계약·수주 건수", "참여 건수", "관련 사업"]
        if not has_agency:
            headers = headers[1:]
        ranking_rows = []
        for item in items:
            detail = item.get("metrics") or {}
            values = [
                item.get("rank"),
                item.get("name"),
                detail.get(
                    "contract_count",
                    detail.get("award_count", detail.get("win_count", 0)),
                ),
                detail.get("participation_count", 0),
                project_titles(item),
            ]
            if has_agency:
                values.insert(0, detail.get("agency_name") or "-")
            ranking_rows.append(values)
        return table(
            headers,
            ranking_rows,
        )

    if (
        metrics.get("target_agency_ranking_mode")
        == "common_suppliers_across_all_agencies"
        and not rankings
    ):
        agency_names = [
            str(item.get("agency_name"))
            for item in agency_results
            if item.get("agency_name")
        ]
        ranking_table = (
            f"<p>{escape('과 '.join(agency_names))} 모두에서 수주한 업체가 없습니다.</p>"
            if agency_names
            else "<p>모든 대상 기관에서 수주한 공통 업체가 없습니다.</p>"
        )
    else:
        ranking_table = ranking_html(rankings)

    def bidder_only_html(items: list[dict[str, Any]]) -> str:
        if not items:
            return ""
        return (
            "<h2>투찰만 한 경쟁업체</h2>"
            "<p>유사 사업에 참여했지만 수주 이력은 확인되지 않은 업체입니다.</p>"
            + table(
                ["순위", "업체", "참여 건수", "참여 사업"],
                [
                    [
                        item.get("rank"),
                        item.get("name"),
                        (item.get("metrics") or {}).get("participation_count", 0),
                        project_titles(item),
                    ]
                    for item in items
                ],
            )
        )

    bidder_only_table = bidder_only_html(metrics.get("bidder_only_rankings") or [])

    def other_agency_html(items: list[dict[str, Any]]) -> str:
        return table(
            ["업체", "기관 역할", "다른 공공기관", "수행 건수", "수행 사업명"],
            [
                [
                    item.get("supplier_name"),
                    item.get("institution_role") or "미분류",
                    item.get("agency_name"),
                    item.get("contract_count"),
                    " · ".join(str(title) for title in (item.get("contract_titles") or []) if title) or "-",
                ]
                for item in items
            ],
        )

    other_agency_table = other_agency_html(metrics.get("other_agency_business") or [])
    evidence_table = table(
        ["출처", "식별자", "제목", "설명", "점수"],
        [
            [
                SOURCE_TYPE_LABELS.get(item.get("source_type"), "분석 근거"),
                item.get("source_id"),
                item.get("title"),
                item.get("description"),
                item.get("score"),
            ]
            for item in evidence
        ],
    )
    similar_table = table(
        ["공고번호", "사업명", "기관", "업무", "IT 분야", "종합 유사도"],
        [[item.get("bid_notice_no"), item.get("title"), item.get("agency_name"), item.get("business_type"), " · ".join(item.get("it_categories") or []), item.get("final_score")] for item in similar],
    )
    business_type_sections = "".join(
        f"<h3>{escape(business_type)} 경쟁업체</h3>{ranking_html(section.get('rankings') or [])}"
        f"{bidder_only_html((section.get('metrics') or {}).get('bidder_only_rankings') or [])}"
        f"<h3>{escape(business_type)} 반복 수주업체의 다른 공공기관 수행사업</h3>"
        f"{other_agency_html((section.get('metrics') or {}).get('other_agency_business') or [])}"
        f"<h3>{escape(business_type)} 유사사업</h3>"
        + table(
            ["공고번호", "사업명", "기관", "IT 분야", "종합 유사도"],
            [
                [item.get("bid_notice_no"), item.get("title"), item.get("agency_name"), " · ".join(item.get("it_categories") or []), item.get("final_score")]
                for item in (section.get("similar_bids") or [])
            ],
        )
        for business_type, section in business_type_results.items()
    )
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>공공조달 관계분석 보고서</title>
<style>body{{font-family:Arial,'Malgun Gothic',sans-serif;margin:36px;color:#17211d}}h1,h2{{color:#073b32}}.meta{{color:#68736d}}.answer{{white-space:pre-wrap;background:#f7f6f0;padding:18px;border-left:5px solid #0b5d4b}}table{{border-collapse:collapse;width:100%;margin:12px 0 28px}}th,td{{border:1px solid #ddd8c8;padding:8px;text-align:left;vertical-align:top}}th{{background:#073b32;color:white}}</style>
</head><body><h1>공공조달 관계분석 보고서</h1>
<p class="meta">분석 ID #{row.analysis_run_id} · {escape(str(row.created_at))}</p>
<h2>질문</h2><p>{escape(row.question)}</p>
<h2>분석 요약</h2><div class="answer">{escape(_display_answer(result.get('answer')))}</div>
<h2>핵심 지표</h2>{metric_table}{agency_metric_table}<h2>순위</h2>{ranking_table}{bidder_only_table}
<h2>반복 수주업체의 다른 공공기관 수행사업</h2>{other_agency_table}
<h2>근거 데이터</h2>{evidence_table}<h2>입력 질문과 유사한 사업</h2>{similar_table}
<h2>업무구분별 경쟁업체·유사사업</h2>{business_type_sections}</body></html>"""
