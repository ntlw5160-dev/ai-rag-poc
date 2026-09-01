from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ProcurementQuestionType(str, Enum):
    AUTO = "auto"
    AGENCY_RELATIONSHIP = "agency_relationship"
    SUPPLIER_EXPANSION = "supplier_expansion"
    COMPETITION_LANDSCAPE = "competition_landscape"
    MAINTENANCE_RELATIONSHIP = "maintenance_relationship"
    MARKET_ECOSYSTEM = "market_ecosystem"


class ProcurementAnalysisRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    question_type: ProcurementQuestionType = ProcurementQuestionType.AUTO
    agency_name: str | None = Field(default=None, max_length=300)
    supplier_name: str | None = Field(default=None, max_length=300)
    start_year: int = Field(default=2022, ge=2000, le=2100)
    end_year: int = Field(default=2025, ge=2000, le=2100)
    business_types: list[str] = Field(default_factory=lambda: ["물품", "공사", "용역"])
    it_only: bool = False
    it_categories: list[str] = Field(default_factory=list)
    top_k: int = Field(default=10, ge=3, le=30)
    generate_summary: bool = True
    use_gds: bool = True

    @model_validator(mode="after")
    def validate_period(self):
        if self.start_year > self.end_year:
            raise ValueError("시작연도는 종료연도보다 클 수 없습니다.")
        allowed = {"물품", "공사", "용역"}
        invalid = set(self.business_types) - allowed
        if invalid:
            raise ValueError(f"지원하지 않는 업무유형입니다: {', '.join(sorted(invalid))}")
        allowed_it = {"AI", "클라우드", "데이터", "보안", "네트워크", "SW개발", "유지보수", "하드웨어"}
        invalid_it = set(self.it_categories) - allowed_it
        if invalid_it:
            raise ValueError(f"지원하지 않는 IT 분야입니다: {', '.join(sorted(invalid_it))}")
        return self


class ProcurementSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    start_year: int = Field(default=2022, ge=2000, le=2100)
    end_year: int = Field(default=2025, ge=2000, le=2100)
    business_types: list[str] = Field(default_factory=lambda: ["물품", "공사", "용역"])
    it_only: bool = False
    it_categories: list[str] = Field(default_factory=list)
    top_k: int = Field(default=10, ge=3, le=30)
    use_reranker: bool = True


class ProcurementSearchHit(BaseModel):
    bid_key: str
    bid_notice_no: str | None = None
    title: str = ""
    business_type: str | None = None
    is_it: bool = False
    it_category: str | None = None
    it_categories: list[str] = Field(default_factory=list)
    notice_date: str | None = None
    agency_name: str | None = None
    vector_score: float = 0.0
    lexical_score: float = 0.0
    fusion_score: float = 0.0
    reranker_score: float | None = None
    final_score: float = 0.0


class ProcurementSearchResponse(BaseModel):
    hits: list[ProcurementSearchHit] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProcurementRankingItem(BaseModel):
    rank: int
    key: str
    name: str
    score: float
    metrics: dict[str, Any] = Field(default_factory=dict)


class ProcurementGraphNode(BaseModel):
    id: str
    label: str
    name: str
    properties: dict[str, Any] = Field(default_factory=dict)


class ProcurementGraphEdge(BaseModel):
    source: str
    target: str
    relationship: str
    properties: dict[str, Any] = Field(default_factory=dict)


class ProcurementEvidence(BaseModel):
    source_type: str
    source_id: str
    title: str
    description: str = ""
    score: float | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class ProcurementAnalysisResponse(BaseModel):
    analysis_run_id: int | None = None
    question: str
    question_type: ProcurementQuestionType
    answer: str
    generated_at: datetime
    filters: dict[str, Any]
    metrics: dict[str, Any] = Field(default_factory=dict)
    rankings: list[ProcurementRankingItem] = Field(default_factory=list)
    evidence: list[ProcurementEvidence] = Field(default_factory=list)
    graph_nodes: list[ProcurementGraphNode] = Field(default_factory=list)
    graph_edges: list[ProcurementGraphEdge] = Field(default_factory=list)
    similar_bids: list[ProcurementSearchHit] = Field(default_factory=list)
    business_type_results: dict[str, dict[str, Any]] = Field(default_factory=dict)
    search_metadata: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ProcurementQuestionTypeInfo(BaseModel):
    code: ProcurementQuestionType
    name: str
    description: str
    required_filters: list[str] = Field(default_factory=list)


class ProcurementAnalysisHealth(BaseModel):
    neo4j: str
    gds: str
    gds_version: str | None = None
    vector_index: str
    fulltext_index: str
    reranker_model: str
    reranker_enabled: bool
    reranker_status: str = "unknown"
    reranker_base_url: str | None = None


class ProcurementAnalysisHistoryItem(BaseModel):
    analysis_run_id: int
    question: str
    question_type: ProcurementQuestionType
    status: str
    created_at: datetime
    requested_by: int
    answer_preview: str = ""
    evidence_count: int = 0
    graph_node_count: int = 0
    similar_bid_count: int = 0


class ProcurementAnalysisHistoryResponse(BaseModel):
    items: list[ProcurementAnalysisHistoryItem] = Field(default_factory=list)
    total: int = 0


class ProcurementAnalysisBulkDeleteRequest(BaseModel):
    analysis_run_ids: list[int] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def deduplicate_run_ids(self):
        self.analysis_run_ids = list(dict.fromkeys(self.analysis_run_ids))
        return self
