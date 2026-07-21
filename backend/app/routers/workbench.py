from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser
from app.database import get_db
from app.models import AnalysisVersion, BidChecklistItem, RfpIssue, RfpRequirement
from app.schemas import RequirementAssessmentUpdate, RfpWorkbenchResponse
from app.services.requirement_service import mark_requirement_reviewed


router = APIRouter(prefix="/rfp-workbench", tags=["rfp-workbench"])

VALID_REVIEW_STATUSES = {"UNREVIEWED", "REVIEWING", "RESPONDED", "CONFIRMED", "EXCLUDED"}
VALID_RISK_LEVELS = {"NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
FALSE_REQUIREMENT_PREFIXES = {"AES", "ARIA", "DES", "RSA", "SHA", "SSL", "TLS"}


def _requirement_prefix(value: str | None) -> str:
    return str(value or "").upper().split("-", 1)[0].strip()


def _is_false_requirement(item: RfpRequirement) -> bool:
    return (
        _requirement_prefix(item.requirement_code) in FALSE_REQUIREMENT_PREFIXES
        or _requirement_prefix(item.requirement_category) in FALSE_REQUIREMENT_PREFIXES
    )


def _requirement_out(item: RfpRequirement) -> dict:
    return {
        "rfp_requirement_id": item.rfp_requirement_id,
        "requirement_code": item.requirement_code,
        "requirement_category": item.requirement_category,
        "requirement_name": item.requirement_name,
        "requirement_definition": item.requirement_definition,
        "requirement_text": item.requirement_text,
        "mandatory_conditions": item.mandatory_conditions_json or [],
        "source_page_start": item.source_page_start,
        "source_page_end": item.source_page_end,
        "source_anchor": item.source_anchor,
        "review_status": item.review_status,
        "response_strategy": item.response_strategy,
        "risk_level": item.risk_level,
        "risk_note": item.risk_note,
        "review_note": item.review_note,
        "reviewed_by": item.reviewed_by,
        "reviewed_at": item.reviewed_at,
        "evidences": [
            {
                "requirement_evidence_id": evidence.requirement_evidence_id,
                "evidence_type": evidence.evidence_type,
                "page_no": evidence.page_no,
                "excerpt": evidence.excerpt,
                "source_anchor": evidence.source_anchor,
            }
            for evidence in item.evidences
        ],
    }


def _checklist_out(item: BidChecklistItem) -> dict:
    return {
        "checklist_item_id": item.checklist_item_id,
        "item_type": item.item_type,
        "item_name": item.item_name,
        "item_description": item.item_description,
        "source_page_no": item.source_page_no,
        "source_anchor": item.source_anchor,
        "is_required": item.is_required,
        "completion_status": item.completion_status,
        "owner_name": item.owner_name,
        "note": item.note,
    }


def _issue_out(item: RfpIssue) -> dict:
    return {
        "rfp_issue_id": item.rfp_issue_id,
        "issue_type": item.issue_type,
        "title": item.title,
        "description": item.description,
        "severity": item.severity,
        "source_anchor": item.source_anchor,
        "status": item.status,
        "resolution_note": item.resolution_note,
    }


@router.get("/versions/{analysis_version_id}", response_model=RfpWorkbenchResponse)
def get_workbench(analysis_version_id: int, _: CurrentUser, db: Session = Depends(get_db)):
    version = db.get(AnalysisVersion, analysis_version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="분석 버전을 찾을 수 없습니다.")

    requirements = (
        db.query(RfpRequirement)
        .options(selectinload(RfpRequirement.evidences))
        .filter(RfpRequirement.analysis_version_id == analysis_version_id)
        .order_by(RfpRequirement.requirement_category, RfpRequirement.requirement_code)
        .all()
    )
    requirements = [item for item in requirements if not _is_false_requirement(item)]
    checklist_items = (
        db.query(BidChecklistItem)
        .filter(BidChecklistItem.analysis_version_id == analysis_version_id)
        .order_by(BidChecklistItem.item_type, BidChecklistItem.checklist_item_id)
        .all()
    )
    issues = (
        db.query(RfpIssue)
        .filter(RfpIssue.analysis_version_id == analysis_version_id)
        .order_by(RfpIssue.severity.desc(), RfpIssue.rfp_issue_id)
        .all()
    )
    return {
        "analysis_version_id": analysis_version_id,
        "requirements": [_requirement_out(item) for item in requirements],
        "checklist_items": [_checklist_out(item) for item in checklist_items],
        "issues": [_issue_out(item) for item in issues],
    }


@router.patch("/requirements/{rfp_requirement_id}")
def update_requirement_assessment(
    rfp_requirement_id: int,
    payload: RequirementAssessmentUpdate,
    current: CurrentUser,
    db: Session = Depends(get_db),
):
    requirement = db.get(RfpRequirement, rfp_requirement_id)
    if requirement is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="요구사항을 찾을 수 없습니다.")

    values = payload.model_dump(exclude_unset=True)
    if "review_status" in values and values["review_status"] not in VALID_REVIEW_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="유효하지 않은 검토 상태입니다.")
    if "risk_level" in values and values["risk_level"] not in VALID_RISK_LEVELS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="유효하지 않은 리스크 수준입니다.")
    for field, value in values.items():
        setattr(requirement, field, value)
    mark_requirement_reviewed(requirement, current.user_id)
    db.commit()
    db.refresh(requirement)
    return _requirement_out(requirement)
