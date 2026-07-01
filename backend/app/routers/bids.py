from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth import CurrentUser
from app.schemas import BidSearchResponse
from app.services.nara_bid_service import BID_OPERATION_BY_TYPE, search_bid_notices

router = APIRouter(prefix="/bids", tags=["bids"])


@router.get("/search", response_model=BidSearchResponse)
def search_bids(
    _: CurrentUser,
    keyword: str | None = Query(None, description="공고명 검색어"),
    demand_org_name: str | None = Query(None, description="수요기관명"),
    start_date: date | None = Query(None, description="공고 시작일"),
    end_date: date | None = Query(None, description="공고 종료일"),
    business_type: str = Query("서비스", description="전체/서비스/물품/공사/외자"),
    notice_type: str | None = Query(None, description="등록공고/정정공고/재공고 등"),
    page_no: int = Query(1, ge=1),
    num_of_rows: int = Query(10, ge=1, le=100),
):
    if business_type != "전체" and business_type not in BID_OPERATION_BY_TYPE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="업무구분이 올바르지 않습니다.")
    try:
        return search_bid_notices(
            keyword=keyword,
            demand_org_name=demand_org_name,
            start_date=start_date,
            end_date=end_date,
            business_type=business_type,
            notice_type=notice_type,
            page_no=page_no,
            num_of_rows=num_of_rows,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc