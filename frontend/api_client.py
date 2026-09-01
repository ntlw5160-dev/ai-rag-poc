from typing import Any

import mimetypes

import httpx
import streamlit as st


class APIError(Exception):
    def __init__(self, message: str, status_code: int | None = None, url: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.url = url


class APIClient:
    @property
    def base_url(self) -> str:
        from config import API_BASE_URL as url

        return url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        token = st.session_state.get("access_token")
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(self, method: str, path: str, **kwargs) -> Any:
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(timeout=kwargs.pop("timeout", 30)) as client:
                response = client.request(method, url, **kwargs)
        except httpx.ConnectError as exc:
            raise APIError(
                f"API 서버에 연결할 수 없습니다. ({url}) - Notebook 2 FastAPI(8000) 실행 및 API_BASE_URL을 확인하세요.",
                url=url,
            ) from exc
        except httpx.TimeoutException as exc:
            raise APIError(f"API 요청 시간이 초과되었습니다: {url}", url=url) from exc
        except httpx.HTTPError as exc:
            raise APIError(f"API 서버와의 연결이 중단되었습니다. 잠시 후 다시 시도해 주세요. ({url})", url=url) from exc

        if response.status_code >= 400:
            detail = response.text
            try:
                body = response.json()
                detail = body.get("detail", detail)
                if isinstance(detail, list):
                    detail = "; ".join(str(x) for x in detail)
            except Exception:
                pass
            raise APIError(
                f"[{response.status_code}] {detail} - {method} {url}",
                status_code=response.status_code,
                url=url,
            )
        if response.status_code == 204:
            return None
        return response.json()

    def _request_bytes(self, method: str, path: str, **kwargs) -> tuple[bytes, str]:
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(timeout=kwargs.pop("timeout", 60)) as client:
                response = client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise APIError(f"API 서버에 연결할 수 없습니다. ({url})", url=url) from exc
        if response.status_code >= 400:
            raise APIError(
                f"[{response.status_code}] {response.text} - {method} {url}",
                status_code=response.status_code,
                url=url,
            )
        return response.content, response.headers.get("content-type", "application/octet-stream")

    def health(self) -> dict:
        return self._request("GET", "/health", timeout=5)

    def login(self, username: str, password: str) -> dict:
        return self._request("POST", "/auth/login", json={"username": username, "password": password}, timeout=60)

    def logout(self) -> dict:
        return self._request("POST", "/auth/logout", json={}, headers=self._headers())

    def register(self, payload: dict) -> dict:
        return self._request("POST", "/users/register", json=payload)

    def get_user(self, user_id: int) -> dict:
        return self._request("GET", f"/users/{user_id}", headers=self._headers())

    def list_users(self, **params) -> list:
        return self._request("GET", "/users", params=params, headers=self._headers())

    def update_user_status(self, user_id: int, status: str, reason: str | None = None) -> dict:
        return self._request(
            "PATCH",
            f"/users/{user_id}/status",
            json={"status": status, "reason": reason},
            headers=self._headers(),
        )

    def update_user(self, user_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/users/{user_id}", json=payload, headers=self._headers())

    def create_project(self, payload: dict) -> dict:
        return self._request("POST", "/projects", json=payload, headers=self._headers())

    def update_project(self, project_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/projects/{project_id}", json=payload, headers=self._headers())

    def get_project(self, project_id: int) -> dict:
        return self._request("GET", f"/projects/{project_id}", headers=self._headers())

    def delete_project(self, project_id: int, force: bool = False) -> dict:
        params = {"force": "true"} if force else None
        return self._request("DELETE", f"/projects/{project_id}", params=params, headers=self._headers())

    def list_projects(self, keyword: str | None = None) -> list:
        params = {"keyword": keyword} if keyword else None
        return self._request("GET", "/projects", params=params, headers=self._headers())

    def upload_document(self, fields: dict, file_name: str, file_bytes: bytes) -> dict:
        url = f"{self.base_url}/documents/upload"
        headers = {"Accept": "application/json"}
        token = st.session_state.get("access_token")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        content_type, _ = mimetypes.guess_type(file_name)
        files = {"file": (file_name, file_bytes, content_type or "application/octet-stream")}
        try:
            with httpx.Client(timeout=120) as client:
                response = client.post(url, data=fields, files=files, headers=headers)
        except httpx.ConnectError as exc:
            raise APIError(f"API 서버에 연결할 수 없습니다. ({url})", url=url) from exc
        if response.status_code >= 400:
            detail = response.text
            try:
                detail = response.json().get("detail", detail)
            except Exception:
                pass
            raise APIError(f"[{response.status_code}] {detail} - POST {url}", status_code=response.status_code, url=url)
        return response.json()

    def list_documents(self, **params) -> list:
        return self._request("GET", "/documents", params=params, headers=self._headers())

    def get_document(self, document_id: int) -> dict:
        return self._request("GET", f"/documents/{document_id}", headers=self._headers())

    def build_knowledge(self, document_id: int, requested_by: int) -> dict:
        return self._request(
            "POST",
            "/knowledge/build",
            json={"document_id": document_id, "requested_by": requested_by},
            timeout=120,
            headers=self._headers(),
        )

    def list_knowledge_jobs(self, **params) -> list:
        return self._request("GET", "/knowledge/jobs", params=params, headers=self._headers())

    def get_knowledge_job(self, job_id: int) -> dict:
        return self._request("GET", f"/knowledge/jobs/{job_id}", headers=self._headers())

    def list_knowledge_chunks(self, job_id: int) -> list:
        return self._request("GET", f"/knowledge/jobs/{job_id}/chunks", headers=self._headers())

    def get_project_experience(self, project_id: int) -> dict:
        return self._request("GET", f"/knowledge/projects/{project_id}/experience", headers=self._headers())
    def rebuild_project_experience(self, project_id: int) -> dict:
        return self._request("POST", f"/knowledge/projects/{project_id}/experience/rebuild", json={}, headers=self._headers(), timeout=120)

    def update_experience_asset(self, asset_type: str, asset_id: int, quality_status: str) -> dict:
        return self._request(
            "PATCH",
            f"/knowledge/experience-assets/{asset_type}/{asset_id}",
            json={"quality_status": quality_status},
            headers=self._headers(),
        )
    def list_project_knowledge_cards(self, **params) -> list:
        return self._request("GET", "/knowledge/cards", params=params, headers=self._headers())


    def search_bids(self, **params) -> dict:
        clean_params = {key: value for key, value in params.items() if value not in (None, "")}
        return self._request("GET", "/bids/search", params=clean_params, headers=self._headers(), timeout=120)

    def search_bid_results(self, **params) -> dict:
        clean_params = {key: value for key, value in params.items() if value not in (None, "")}
        return self._request("GET", "/bids/results", params=clean_params, headers=self._headers(), timeout=300)

    def get_bid_result_opening(self, bid_notice_no: str, **params) -> dict:
        clean_params = {key: value for key, value in params.items() if value not in (None, "")}
        return self._request(
            "GET",
            f"/bids/results/{bid_notice_no}/opening",
            params=clean_params,
            headers=self._headers(),
            timeout=120,
        )

    def register_bid_rfp(self, payload: dict) -> dict:
        return self._request("POST", "/bids/register-rfp", json=payload, headers=self._headers(), timeout=120)

    def run_analysis(self, document_id: int, requested_by: int, memo: str | None = None) -> dict:
        return self._request(
            "POST",
            "/analyses/run",
            json={"document_id": document_id, "requested_by": requested_by, "memo": memo},
            timeout=30,
            headers=self._headers(),
        )

    def get_analysis_status(self, analysis_id: int) -> dict:
        return self._request("GET", f"/analyses/{analysis_id}/status", headers=self._headers())

    def cancel_analysis(self, analysis_id: int) -> dict:
        return self._request("POST", f"/analyses/{analysis_id}/cancel", json={}, headers=self._headers())

    def list_analyses(self, **params) -> list:
        return self._request("GET", "/analyses", params=params, headers=self._headers())

    def get_analysis_results(self, analysis_version_id: int) -> dict:
        return self._request(
            "GET",
            "/analysis-results",
            params={"analysis_version_id": analysis_version_id},
            headers=self._headers(),
        )

    def manual_edit(self, payload: dict) -> dict:
        return self._request("POST", "/analysis-results/manual-edit", json=payload, headers=self._headers(), timeout=60)

    def create_reanalysis_request(self, payload: dict) -> dict:
        return self._request("POST", "/reanalysis-requests", json=payload, headers=self._headers())

    def get_reanalysis_status(self, request_id: int) -> dict:
        return self._request("GET", f"/reanalysis-requests/{request_id}/status", headers=self._headers())

    def run_reanalysis(self, request_id: int, payload: dict) -> dict:
        return self._request(
            "POST",
            f"/reanalysis-requests/{request_id}/run",
            json=payload,
            timeout=300,
            headers=self._headers(),
        )

    def list_analysis_versions(self, analysis_id: int) -> list:
        return self._request(
            "GET",
            "/analysis-versions",
            params={"analysis_id": analysis_id},
            headers=self._headers(),
        )

    def get_analysis_version(self, analysis_version_id: int) -> dict:
        return self._request("GET", f"/analysis-versions/{analysis_version_id}", headers=self._headers())

    def get_rfp_workbench(self, analysis_version_id: int) -> dict:
        return self._request("GET", f"/rfp-workbench/versions/{analysis_version_id}", headers=self._headers())

    def update_requirement_assessment(self, requirement_id: int, payload: dict) -> dict:
        return self._request(
            "PATCH",
            f"/rfp-workbench/requirements/{requirement_id}",
            json=payload,
            headers=self._headers(),
        )

    def get_result_types(self) -> list:
        return self._request("GET", "/codes/result-types", headers=self._headers())

    def list_prompts(self) -> list:
        return self._request("GET", "/prompts", headers=self._headers())

    def update_prompt(self, result_type_code: str, payload: dict) -> dict:
        return self._request("PATCH", f"/prompts/{result_type_code}", json=payload, headers=self._headers())

    def run_procurement_analysis(self, payload: dict) -> dict:
        return self._request(
            "POST", "/procurement-analysis/run", json=payload, headers=self._headers(), timeout=900
        )

    def search_procurement(self, payload: dict) -> dict:
        return self._request(
            "POST", "/procurement-analysis/search", json=payload, headers=self._headers(), timeout=300
        )

    def procurement_analysis_health(self) -> dict:
        return self._request("GET", "/procurement-analysis/health", headers=self._headers(), timeout=30)

    def list_procurement_analyses(self, **params) -> dict:
        return self._request(
            "GET", "/procurement-analysis/history", params=params, headers=self._headers(), timeout=60
        )

    def get_procurement_analysis(self, analysis_run_id: int) -> dict:
        return self._request(
            "GET", f"/procurement-analysis/history/{analysis_run_id}", headers=self._headers(), timeout=60
        )

    def delete_procurement_analysis(self, analysis_run_id: int) -> None:
        self._request(
            "DELETE",
            f"/procurement-analysis/history/{analysis_run_id}",
            headers=self._headers(),
            timeout=60,
        )

    def delete_procurement_analyses(self, analysis_run_ids: list[int]) -> dict:
        return self._request(
            "POST",
            "/procurement-analysis/history/bulk-delete",
            json={"analysis_run_ids": analysis_run_ids},
            headers=self._headers(),
            timeout=60,
        )

    def download_procurement_report(self, analysis_run_id: int) -> tuple[bytes, str]:
        return self._request_bytes(
            "GET",
            f"/procurement-analysis/history/{analysis_run_id}/report",
            headers=self._headers(),
            timeout=60,
        )

    def get_procurement_admin_status(self) -> dict:
        return self._request(
            "GET", "/procurement-analysis/admin/status", headers=self._headers(), timeout=60
        )


api = APIClient()
