from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    user_id: int
    username: str
    name: str
    email: str
    phone: str | None = None
    role: str
    status: str
    message: str
    access_token: str


class LogoutRequest(BaseModel):
    user_id: int | None = None


class UserRegisterRequest(BaseModel):
    username: str
    password: str
    name: str
    email: EmailStr
    phone: str | None = None


class UserRegisterResponse(BaseModel):
    user_id: int
    status: str
    message: str


class UserOut(BaseModel):
    user_id: int
    username: str
    name: str
    email: str
    phone: str | None
    role: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class UserStatusUpdate(BaseModel):
    status: str
    reason: str | None = None


class UserUpdate(BaseModel):
    name: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    role: str | None = None
    password: str | None = None
    status: str | None = None


class ProjectCreate(BaseModel):
    project_name: str
    description: str | None = None
    created_by: int | None = None


class ProjectUpdate(BaseModel):
    project_name: str | None = None
    description: str | None = None


class ProjectOut(BaseModel):
    project_id: int
    project_name: str
    description: str | None
    created_by: int
    created_at: datetime

    model_config = {"from_attributes": True}


class ProjectDetailOut(ProjectOut):
    documents: list["DocumentOut"] = []


class DocumentOut(BaseModel):
    document_id: int
    document_type_code: str
    project_id: int
    title: str
    original_file_name: str
    file_path: str
    file_size: int
    mime_type: str
    uploader_id: int
    uploaded_at: datetime
    description: str | None = None

    model_config = {"from_attributes": True}


class DocumentUploadResponse(BaseModel):
    document_id: int
    message: str


class KnowledgeBuildRequest(BaseModel):
    document_id: int
    requested_by: int | None = None


class KnowledgeRebuildRequest(BaseModel):
    document_id: int
    requested_by: int | None = None
    reason: str | None = None


class KnowledgeJobOut(BaseModel):
    knowledge_job_id: int
    document_id: int
    requested_by: int
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    chunk_count: int
    embedding_count: int
    error_message: str | None

    model_config = {"from_attributes": True}


class KnowledgeSearchTestRequest(BaseModel):
    query_text: str
    filters: dict[str, Any] | None = None


class ChunkSearchResult(BaseModel):
    chunk_id: int
    document_id: int
    chunk_no: int
    page_no: int | None
    chunk_text: str
    similarity_score: float


class ProjectKnowledgeCardOut(BaseModel):
    knowledge_card_id: int
    project_id: int
    project_name: str | None = None
    document_id: int
    document_name: str | None = None
    card_category: str | None = None
    business_type: str | None = None
    environment: str | None = None
    requirements: list[str] = []
    strategies: list[str] = []
    differentiation: list[str] = []
    risks: list[str] = []
    checkpoints: list[str] = []
    summary: str
    similarity_score: float | None = None


class AnalysisRunRequest(BaseModel):
    document_id: int
    requested_by: int | None = None
    memo: str | None = None


class AnalysisRunResponse(BaseModel):
    analysis_id: int
    analysis_version_id: int | None = None
    status: str


class AnalysisStatusResponse(BaseModel):
    status: str
    message: str
    analysis_version_id: int | None = None
    analysis_id: int | None = None
    requested_at: datetime | None = None
    elapsed_seconds: int | None = None
    is_finished: bool = False
    version_count: int = 0
    error_message: str | None = None


class AnalysisOut(BaseModel):
    analysis_id: int
    document_id: int
    requested_by: int
    requested_at: datetime
    status: str
    memo: str | None
    error_message: str | None = None
    version_count: int = 0

    model_config = {"from_attributes": True}


class AnalysisResultItem(BaseModel):
    result_type_code: str
    type_name: str | None = None
    result_html: str


class AnalysisKnowledgeEvidence(BaseModel):
    rank_no: int
    similarity_score: float | None = None
    source_type: str = "지식 청크"
    source_project_id: int | None = None
    source_project_name: str | None = None
    source_document_id: int | None = None
    source_document_name: str | None = None
    chunk_id: int | None = None
    chunk_no: int | None = None
    page_no: int | None = None
    section_title: str | None = None
    evidence_text: str
    used_in_section: str = "전체 분석"


class AnalysisResultsResponse(BaseModel):
    analysis_version_id: int
    results: list[AnalysisResultItem]
    knowledge_evidence: list[AnalysisKnowledgeEvidence] = []


class ManualEditRequest(BaseModel):
    analysis_id: int
    version_no: int | None = None
    version_memo: str
    change_reason: str | None = None
    result_htmls: dict[str, str]
    created_by: int | None = None


class ManualEditResponse(BaseModel):
    analysis_version_id: int
    message: str


class ReanalysisRequestCreate(BaseModel):
    analysis_id: int
    requested_by: int | None = None
    reason: str


class ReanalysisRequestOut(BaseModel):
    request_id: int
    status: str


class ReanalysisRunRequest(BaseModel):
    version_no: int | None = None
    version_memo: str | None = None


class ReanalysisRunResponse(BaseModel):
    analysis_version_id: int
    status: str


class AnalysisVersionOut(BaseModel):
    analysis_version_id: int
    analysis_id: int
    version_no: int
    change_type_code: str
    change_reason: str | None
    version_memo: str | None
    created_by: int
    created_at: datetime

    model_config = {"from_attributes": True}


class AnalysisVersionDetailOut(AnalysisVersionOut):
    results: list[AnalysisResultItem] = []


class RequirementEvidenceOut(BaseModel):
    requirement_evidence_id: int
    evidence_type: str
    page_no: int | None
    excerpt: str
    source_anchor: str | None


class RfpRequirementOut(BaseModel):
    rfp_requirement_id: int
    requirement_code: str
    requirement_category: str
    requirement_name: str
    requirement_definition: str | None
    requirement_text: str
    mandatory_conditions: list[str] = []
    source_page_start: int | None
    source_page_end: int | None
    source_anchor: str | None
    review_status: str
    response_strategy: str | None
    risk_level: str
    risk_note: str | None
    review_note: str | None
    reviewed_by: int | None
    reviewed_at: datetime | None
    evidences: list[RequirementEvidenceOut] = []


class RequirementAssessmentUpdate(BaseModel):
    review_status: str | None = None
    response_strategy: str | None = None
    risk_level: str | None = None
    risk_note: str | None = None
    review_note: str | None = None


class BidChecklistItemOut(BaseModel):
    checklist_item_id: int
    item_type: str
    item_name: str
    item_description: str | None
    source_page_no: int | None
    source_anchor: str | None
    is_required: bool
    completion_status: str
    owner_name: str | None
    note: str | None


class RfpIssueOut(BaseModel):
    rfp_issue_id: int
    issue_type: str
    title: str
    description: str
    severity: str
    source_anchor: str | None
    status: str
    resolution_note: str | None


class RfpWorkbenchResponse(BaseModel):
    analysis_version_id: int
    requirements: list[RfpRequirementOut]
    checklist_items: list[BidChecklistItemOut]
    issues: list[RfpIssueOut]


class CodeItem(BaseModel):
    code: str
    name: str
    description: str | None = None


class KnowledgeChunkOut(BaseModel):
    chunk_id: int
    knowledge_job_id: int
    document_id: int
    chunk_no: int
    page_no: int | None
    section_title: str | None
    chunk_text: str
    created_at: datetime

    model_config = {"from_attributes": True}


class PromptOut(BaseModel):
    prompt_id: int
    result_type_code: str
    prompt_title: str
    prompt_content: str
    is_active: bool
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class PromptUpdate(BaseModel):
    prompt_title: str | None = None
    prompt_content: str
    is_active: bool | None = True


class BidNoticeAttachmentOut(BaseModel):
    file_name: str
    file_url: str


class BidNoticeOut(BaseModel):
    notice_id: str
    business_type: str
    bid_notice_no: str
    bid_notice_ord: str
    notice_name: str
    demand_org_name: str | None = None
    notice_org_name: str | None = None
    notice_date: str | None = None
    bid_close_datetime: str | None = None
    notice_status: str | None = None
    contract_method: str | None = None
    award_method: str | None = None
    bid_method: str | None = None
    budget_amount: str | None = None
    estimated_price: str | None = None
    detail_url: str | None = None
    original_url: str | None = None
    attachments: list[BidNoticeAttachmentOut] = Field(default_factory=list)
    raw: dict = Field(default_factory=dict)


class BidSearchResponse(BaseModel):
    search_id: str | None = None
    page_no: int
    num_of_rows: int
    api_total_count: int
    filtered_count: int
    items: list[BidNoticeOut]
    errors: list[str] = Field(default_factory=list)


class BidResultOut(BaseModel):
    result_id: str
    business_type: str
    bid_notice_no: str | None = None
    bid_notice_ord: str | None = None
    bid_clsfc_no: str | None = None
    rebid_no: str | None = None
    notice_status: str | None = None
    notice_name: str | None = None
    demand_org_name: str | None = None
    notice_org_name: str | None = None
    open_date: str | None = None
    award_date: str | None = None
    result_status: str | None = None
    progress_status: str | None = None
    contract_method: str | None = None
    award_method: str | None = None
    bid_method: str | None = None
    estimated_price: str | None = None
    budget_amount: str | None = None
    award_amount: str | None = None
    award_rate: str | None = None
    participant_count: str | None = None
    prospective_winner_name: str | None = None
    bid_amount: str | None = None
    bid_rate: str | None = None
    winner_name: str | None = None
    winner_ceo_name: str | None = None
    winner_business_no: str | None = None
    matched_company_name: str | None = None
    matched_company_business_no: str | None = None
    matched_company_bid_amount: str | None = None
    matched_company_bid_rate: str | None = None
    matched_company_status: str | None = None
    matched_company_rank: str | None = None
    matched_company_note: str | None = None
    detail_url: str | None = None
    opening_result_url: str | None = None
    raw: dict = Field(default_factory=dict)


class BidResultSearchResponse(BaseModel):
    search_id: str | None = None
    page_no: int
    num_of_rows: int
    api_total_count: int
    filtered_count: int
    items: list[BidResultOut]
    errors: list[str] = Field(default_factory=list)


class BidResultParticipantOut(BaseModel):
    rank: str | None = None
    company_name: str | None = None
    business_no: str | None = None
    ceo_name: str | None = None
    bid_amount: str | None = None
    bid_rate: str | None = None
    bid_datetime: str | None = None
    result_status: str | None = None
    loss_reason: str | None = None
    note: str | None = None
    raw: dict = Field(default_factory=dict)


class BidOpeningDetailResponse(BaseModel):
    bid_notice_no: str
    bid_notice_ord: str | None = None
    bid_clsfc_no: str | None = None
    rebid_no: str | None = None
    participant_count: int = 0
    participants: list[BidResultParticipantOut] = Field(default_factory=list)
    failure_reasons: list[str] = Field(default_factory=list)
    rebid_reasons: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class BidRfpRegisterRequest(BaseModel):
    project_name: str
    project_description: str | None = None
    notice_name: str
    bid_notice_no: str | None = None
    demand_org_name: str | None = None
    notice_org_name: str | None = None
    detail_url: str | None = None
    attachment_file_name: str
    attachment_file_url: str


class BidRfpRegisterResponse(BaseModel):
    project_id: int
    project_name: str
    document_id: int
    document_title: str
    message: str
