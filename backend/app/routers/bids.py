from datetime import date

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database import get_db
from app.models import Document, DocumentType, Project
from app.schemas import (
    BidOpeningDetailResponse,
    BidResultSearchResponse,
    BidRfpRegisterRequest,
    BidRfpRegisterResponse,
    BidSearchResponse,
)
from app.services.file_storage import delete_file, save_pdf_bytes
from app.services.nara_bid_service import BID_OPERATION_BY_TYPE, search_bid_notices
from app.services.nara_result_service import RESULT_OPERATION_BY_TYPE, get_bid_opening_details, search_bid_results

router = APIRouter(prefix="/bids", tags=["bids"])


def _normalize_project_name(name: str) -> str:
    return " ".join((name or "").split()).strip()


def _download_pdf(url: str) -> bytes:
    try:
        response = httpx.get(url, timeout=60, follow_redirects=True, headers={"User-Agent": "RFP-Analysis-System/1.0"})
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ValueError(f"첨부파일 다운로드에 실패했습니다: {exc}") from exc
    content = response.content
    if not content.startswith(b"%PDF-"):
        raise ValueError("선택한 첨부파일이 PDF가 아니거나 다운로드 응답이 PDF가 아닙니다.")
    return content


@router.get("/search", response_model=BidSearchResponse)
def search_bids(
    _: CurrentUser,
    keyword: str | None = Query(None, description="공고명 검색어"),
    demand_org_name: str | None = Query(None, description="수요기관명"),
    start_date: date | None = Query(None, description="공고 시작일"),
    end_date: date | None = Query(None, description="공고 종료일"),
    business_type: str = Query("전체", description="전체/서비스/물품/공사/외자"),
    business_types: str | None = Query(None, description="물품,일반용역,기술용역,공사,기타 복수 선택"),
    notice_type: str | None = Query(None, description="등록공고/정정공고/재공고 등"),
    min_estimated_price: int | None = Query(None, ge=0, description="최소 추정가격"),
    max_estimated_price: int | None = Query(None, ge=0, description="최대 추정가격"),
    exclude_closed: bool = Query(False, description="현재 한국시간 기준 입찰마감 공고 제외"),
    latest_only: bool = Query(True, description="공고번호별 최신 차수만 표시"),
    page_no: int = Query(1, ge=1),
    num_of_rows: int = Query(100, ge=1, le=100),
    search_id: str | None = Query(None, description="이전 검색결과 스냅샷 식별자"),
):
    selected_business_types = [item.strip() for item in (business_types or "").split(",") if item.strip()]
    allowed_types = set(BID_OPERATION_BY_TYPE)
    if business_type != "전체" and business_type not in BID_OPERATION_BY_TYPE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="업무구분이 올바르지 않습니다.")
    if any(item not in allowed_types for item in selected_business_types):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="선택한 업무구분이 올바르지 않습니다.")
    if min_estimated_price is not None and max_estimated_price is not None and min_estimated_price > max_estimated_price:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="최소 추정가격은 최대 추정가격보다 클 수 없습니다.")
    try:
        return search_bid_notices(
            keyword=keyword,
            demand_org_name=demand_org_name,
            start_date=start_date,
            end_date=end_date,
            business_type=business_type,
            business_types=selected_business_types or None,
            notice_type=notice_type,
            min_estimated_price=min_estimated_price,
            max_estimated_price=max_estimated_price,
            exclude_closed=exclude_closed,
            latest_only=latest_only,
            page_no=page_no,
            num_of_rows=num_of_rows,
            search_id=search_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/results", response_model=BidResultSearchResponse)
def search_results(
    _: CurrentUser,
    keyword: str | None = Query(None, description="공고명/공고번호/낙찰업체 검색어"),
    notice_name: str | None = Query(None, description="공고명"),
    bid_notice_no: str | None = Query(None, description="입찰공고번호"),
    demand_org_name: str | None = Query(None, description="수요기관명"),
    company_name: str | None = Query(None, description="낙찰/참여업체명"),
    start_date: date | None = Query(None, description="개찰/낙찰 조회 시작일"),
    end_date: date | None = Query(None, description="개찰/낙찰 조회 종료일"),
    business_type: str = Query("전체", description="전체/서비스/물품/공사/외자"),
    business_types: str | None = Query(None, description="물품,일반용역,기술용역,공사,기타 복수 선택"),
    min_estimated_price: int | None = Query(None, ge=0, description="최소 추정가격"),
    max_estimated_price: int | None = Query(None, ge=0, description="최대 추정가격"),
    page_no: int = Query(1, ge=1),
    num_of_rows: int = Query(100, ge=1, le=100),
    search_id: str | None = Query(None, description="이전 검색결과 스냅샷 식별자"),
):
    selected_business_types = [item.strip() for item in (business_types or "").split(",") if item.strip()]
    allowed_types = set(RESULT_OPERATION_BY_TYPE) | {"기타"}
    if business_type != "전체" and business_type not in RESULT_OPERATION_BY_TYPE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="업무구분이 올바르지 않습니다.")
    if any(item not in allowed_types for item in selected_business_types):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="선택한 업무구분이 올바르지 않습니다.")
    if min_estimated_price is not None and max_estimated_price is not None and min_estimated_price > max_estimated_price:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="최소 추정가격은 최대 추정가격보다 클 수 없습니다.")
    try:
        return search_bid_results(
            keyword=keyword,
            notice_name=notice_name,
            bid_notice_no=bid_notice_no,
            demand_org_name=demand_org_name,
            company_name=company_name,
            start_date=start_date,
            end_date=end_date,
            business_type=business_type,
            business_types=selected_business_types or None,
            min_estimated_price=min_estimated_price,
            max_estimated_price=max_estimated_price,
            page_no=page_no,
            num_of_rows=num_of_rows,
            search_id=search_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/results/{bid_notice_no}/opening", response_model=BidOpeningDetailResponse)
def get_result_opening_details(
    bid_notice_no: str,
    _: CurrentUser,
    bid_notice_ord: str | None = Query(None),
    bid_clsfc_no: str | None = Query(None),
    rebid_no: str | None = Query(None),
    business_type: str | None = Query(None),
    winner_name: str | None = Query(None),
):
    try:
        return get_bid_opening_details(
            bid_notice_no=bid_notice_no,
            bid_notice_ord=bid_notice_ord,
            bid_clsfc_no=bid_clsfc_no,
            rebid_no=rebid_no,
            business_type=business_type,
            winner_name=winner_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/register-rfp", response_model=BidRfpRegisterResponse)
def register_bid_rfp(payload: BidRfpRegisterRequest, current: CurrentUser, db: Session = Depends(get_db)):
    project_name = _normalize_project_name(payload.project_name)
    if not project_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="프로젝트명을 입력하세요.")
    existing_project = db.query(Project).filter(Project.project_name == project_name).first()
    if db.get(DocumentType, "RFP") is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="RFP 문서 유형 코드가 없습니다.")
    file_name = (payload.attachment_file_name or "").strip()
    if not file_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PDF 첨부파일만 RFP 분석 대상으로 등록할 수 있습니다.")

    stored_name = None
    file_path = None
    try:
        content = _download_pdf(payload.attachment_file_url)
        stored_name, file_path, file_size = save_pdf_bytes(file_name, content)
        description_parts = [
            "나라장터 입찰공고에서 등록",
            f"공고번호: {payload.bid_notice_no or '-'}",
            f"수요기관: {payload.demand_org_name or '-'}",
            f"공고기관: {payload.notice_org_name or '-'}",
            f"원문: {payload.detail_url or '-'}",
        ]
        project_created = existing_project is None
        if existing_project is None:
            project = Project(
                project_name=project_name,
                description=payload.project_description or "\n".join(description_parts),
                created_by=current.user_id,
            )
            db.add(project)
            db.flush()
        else:
            project = existing_project
        document_title = payload.notice_name or file_name
        document = Document(
            document_type_code="RFP",
            project_id=project.project_id,
            title=document_title[:300],
            original_file_name=file_name[:255],
            stored_file_name=stored_name,
            file_path=file_path,
            file_size=file_size,
            uploader_id=current.user_id,
            description="\n".join(description_parts),
        )
        db.add(document)
        db.commit()
        db.refresh(project)
        db.refresh(document)
    except ValueError as exc:
        db.rollback()
        if file_path:
            delete_file(file_path)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        if file_path:
            delete_file(file_path)
        raise

    return BidRfpRegisterResponse(
        project_id=project.project_id,
        project_name=project.project_name,
        document_id=document.document_id,
        document_title=document.title,
        message=(
            "입찰공고 PDF가 새 프로젝트의 RFP 문서로 등록되었습니다."
            if project_created
            else "입찰공고 PDF가 기존 프로젝트의 RFP 문서로 추가 등록되었습니다."
        ),
    )
