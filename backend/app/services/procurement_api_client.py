from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import math
import os
import time
from typing import Any, Literal

import httpx

from app.config import settings


CONTRACT_API_BASE_URL = "https://apis.data.go.kr/1230000/ao/CntrctInfoService"
PRESPEC_API_BASE_URL = "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService"
ORDER_PLAN_API_BASE_URL = "https://apis.data.go.kr/1230000/ao/OrderPlanSttusService"

DateStyle = Literal["datetime", "date", "month"]
AgencyValue = Literal["name", "code"]


@dataclass(frozen=True)
class ProcurementOperation:
    api_name: str
    operation_name: str
    business_type: str
    base_url: str
    date_style: DateStyle
    start_param: str
    end_param: str
    agency_param: str
    agency_value: AgencyValue
    static_params: dict[str, str] = field(default_factory=dict)
    job_suffix: str = ""

    @property
    def job_operation_name(self) -> str:
        if not self.job_suffix:
            return self.operation_name
        return f"{self.operation_name}#{self.job_suffix}"

    @property
    def endpoint_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/{self.operation_name}"


@dataclass(frozen=True)
class ProcurementPage:
    payload: dict[str, Any]
    request_params: dict[str, Any]
    total_count: int
    item_count: int

    @property
    def total_pages(self) -> int:
        rows = int(self.request_params.get("numOfRows") or 1)
        return max(1, math.ceil(self.total_count / max(rows, 1)))


class ProcurementApiError(RuntimeError):
    pass


def _business_operation_map(prefix: str) -> dict[str, str]:
    return {
        "물품": f"{prefix}ThngPPSSrch",
        "공사": f"{prefix}CnstwkPPSSrch",
        "용역": f"{prefix}ServcPPSSrch",
    }


def build_procurement_operations(business_types: list[str]) -> list[ProcurementOperation]:
    supported_types = {"물품", "공사", "용역"}
    unknown = sorted(set(business_types) - supported_types)
    if unknown:
        raise ValueError(f"지원하지 않는 업무 구분입니다: {', '.join(unknown)}")

    operation_groups = (
        (
            "bid_notice",
            settings.nara_api_base_url,
            _business_operation_map("getBidPblancListInfo"),
            "datetime",
            "inqryBgnDt",
            "inqryEndDt",
            "dminsttNm",
            "name",
            {"inqryDiv": "1"},
        ),
        (
            "opening_result",
            settings.nara_result_api_base_url,
            _business_operation_map("getOpengResultListInfo"),
            "datetime",
            "inqryBgnDt",
            "inqryEndDt",
            "dminsttNm",
            "name",
            {"inqryDiv": "2"},
        ),
        (
            "successful_bid",
            settings.nara_result_api_base_url,
            _business_operation_map("getScsbidListSttus"),
            "datetime",
            "inqryBgnDt",
            "inqryEndDt",
            "dminsttNm",
            "name",
            {"inqryDiv": "2"},
        ),
        (
            "order_plan",
            ORDER_PLAN_API_BASE_URL,
            _business_operation_map("getOrderPlanSttusList"),
            "month",
            "orderBgnYm",
            "orderEndYm",
            "orderInsttCd",
            "code",
            {},
        ),
    )

    operations: list[ProcurementOperation] = []
    for business_type in business_types:
        for (
            api_name,
            base_url,
            operation_map,
            date_style,
            start_param,
            end_param,
            agency_param,
            agency_value,
            static_params,
        ) in operation_groups:
            operations.append(
                ProcurementOperation(
                    api_name=api_name,
                    operation_name=operation_map[business_type],
                    business_type=business_type,
                    base_url=base_url,
                    date_style=date_style,
                    start_param=start_param,
                    end_param=end_param,
                    agency_param=agency_param,
                    agency_value=agency_value,
                    static_params=static_params,
                )
            )

        contract_operation = _business_operation_map("getCntrctInfoList")[business_type]
        for institution_role in ("order", "demand"):
            operations.append(
                ProcurementOperation(
                    api_name="contract",
                    operation_name=contract_operation,
                    business_type=business_type,
                    base_url=CONTRACT_API_BASE_URL,
                    date_style="date",
                    start_param="inqryBgnDate",
                    end_param="inqryEndDate",
                    agency_param="insttCd",
                    agency_value="code",
                    static_params={
                        "inqryDiv": "1",
                        "insttDivCd": "1" if institution_role == "order" else "2",
                    },
                    job_suffix=f"{institution_role}_instt",
                )
            )

        prespec_operation = {
            "물품": "getInsttAcctoThngListInfoThng",
            "공사": "getInsttAcctoThngListInfoCnstwk",
            "용역": "getInsttAcctoThngListInfoServc",
        }[business_type]
        for institution_role, agency_param in (
            ("order", "orderInsttNm"),
            ("demand", "rlDminsttNm"),
        ):
            operations.append(
                ProcurementOperation(
                    api_name="prespec",
                    operation_name=prespec_operation,
                    business_type=business_type,
                    base_url=PRESPEC_API_BASE_URL,
                    date_style="date",
                    start_param="inqryBgnDt",
                    end_param="inqryEndDt",
                    agency_param=agency_param,
                    agency_value="name",
                    static_params={"inqryDiv": "1"},
                    job_suffix=f"{institution_role}_instt",
                )
            )

    return operations


def _date_value(value: date, style: DateStyle, *, end: bool) -> str:
    if style == "datetime":
        return value.strftime("%Y%m%d") + ("2359" if end else "0000")
    if style == "month":
        return value.strftime("%Y%m")
    return value.strftime("%Y%m%d")


def _response_items(payload: dict[str, Any]) -> list[Any]:
    body = payload.get("response", {}).get("body") or {}
    items = body.get("items") or []
    if isinstance(items, list):
        return items
    if isinstance(items, dict):
        nested = items.get("item") or []
        if isinstance(nested, list):
            return nested
        if isinstance(nested, dict):
            return [nested]
    return []


def _safe_params(params: dict[str, Any]) -> dict[str, Any]:
    secret_names = {"servicekey", "apikey", "api_key", "authkey"}
    return {key: value for key, value in params.items() if key.lower() not in secret_names}


class ProcurementApiClient:
    def __init__(
        self,
        *,
        service_key: str | None = None,
        page_size: int | None = None,
        max_retries: int | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        self.service_key = (
            service_key
            or settings.data_go_kr_service_key
            or os.getenv("DATA_GO_KR_SERVICE_KEY", "")
            or settings.nara_api_key
            or settings.nara_result_api_key
        ).strip()
        if not self.service_key:
            raise ValueError("DATA_GO_KR_SERVICE_KEY가 설정되지 않았습니다.")

        self.page_size = max(1, int(page_size or settings.procurement_page_size))
        self.max_retries = max(1, int(max_retries or settings.procurement_max_retries))
        self.timeout_seconds = max(1, int(timeout_seconds or settings.nara_api_timeout_seconds))
        self._client = httpx.Client(timeout=self.timeout_seconds)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ProcurementApiClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def fetch_page(
        self,
        operation: ProcurementOperation,
        *,
        period_start: date,
        period_end: date,
        page_no: int,
        agency_code: str,
        agency_name: str,
    ) -> ProcurementPage:
        agency_value = agency_code if operation.agency_value == "code" else agency_name
        params: dict[str, Any] = {
            "serviceKey": self.service_key,
            "pageNo": page_no,
            "numOfRows": self.page_size,
            "type": "json",
            operation.start_param: _date_value(period_start, operation.date_style, end=False),
            operation.end_param: _date_value(period_end, operation.date_style, end=True),
            operation.agency_param: agency_value,
            **operation.static_params,
        }

        return self.fetch_endpoint_page(
            endpoint_url=operation.endpoint_url,
            api_name=operation.api_name,
            operation_name=operation.job_operation_name,
            params=params,
        )

    def fetch_endpoint_page(
        self,
        *,
        endpoint_url: str,
        api_name: str,
        operation_name: str,
        params: dict[str, Any],
    ) -> ProcurementPage:
        request_params = {
            "pageNo": 1,
            "numOfRows": self.page_size,
            "type": "json",
            **params,
        }
        if not any(key.lower() == "servicekey" for key in request_params):
            request_params["serviceKey"] = self.service_key
        payload: dict[str, Any] | None = None
        last_error_message = "알 수 없는 통신 오류"
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self._client.get(endpoint_url, params=request_params)
                if response.status_code == 429 or response.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"일시적인 HTTP 오류: {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ProcurementApiError("JSON 객체가 아닌 응답을 받았습니다.")
                break
            except httpx.HTTPStatusError as exc:
                last_error_message = f"HTTP {exc.response.status_code}"
                status_code = exc.response.status_code
                if attempt >= self.max_retries or (400 <= status_code < 500 and status_code != 429):
                    break
                retry_after = exc.response.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else 5 * (2 ** (attempt - 1))
                except ValueError:
                    delay = 5 * (2 ** (attempt - 1))
                time.sleep(min(delay, 60))
            except httpx.HTTPError as exc:
                last_error_message = type(exc).__name__
                if attempt >= self.max_retries:
                    break
                time.sleep(min(2 ** (attempt - 1), 8))
            except (ValueError, ProcurementApiError) as exc:
                last_error_message = str(exc)
                if attempt >= self.max_retries:
                    break
                time.sleep(min(2 ** (attempt - 1), 8))

        if payload is None:
            raise ProcurementApiError(
                f"{api_name}/{operation_name} 요청 실패: "
                f"{last_error_message}"
            )

        response_root = payload.get("response") or {}
        header = response_root.get("header") or {}
        result_code = str(header.get("resultCode") or "00")
        if result_code != "00":
            message = header.get("resultMsg") or result_code
            raise ProcurementApiError(
                f"{api_name}/{operation_name} API 오류: {message}"
            )

        body = response_root.get("body") or {}
        try:
            total_count = int(body.get("totalCount") or 0)
        except (TypeError, ValueError):
            total_count = 0

        safe_params = _safe_params(request_params)
        safe_params["endpoint"] = endpoint_url
        return ProcurementPage(
            payload=payload,
            request_params=safe_params,
            total_count=total_count,
            item_count=len(_response_items(payload)),
        )
