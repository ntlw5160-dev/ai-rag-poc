from typing import Any

import httpx
import streamlit as st

from config import API_BASE_URL


class APIError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class APIClient:
    def __init__(self, base_url: str = API_BASE_URL):
        self.base_url = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        token = st.session_state.get("access_token")
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _handle(self, response: httpx.Response) -> Any:
        if response.status_code >= 400:
            detail = response.text
            try:
                detail = response.json().get("detail", detail)
            except Exception:
                pass
            raise APIError(str(detail), response.status_code)
        if response.status_code == 204:
            return None
        return response.json()

    def login(self, username: str, password: str) -> dict:
        with httpx.Client(timeout=60) as client:
            data = self._handle(
                client.post(f"{self.base_url}/auth/login", json={"username": username, "password": password})
            )
            return data

    def logout(self) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.post(f"{self.base_url}/auth/logout", json={}, headers=self._headers()))

    def register(self, payload: dict) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.post(f"{self.base_url}/users/register", json=payload))

    def list_users(self, **params) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/users", params=params, headers=self._headers()))

    def update_user_status(self, user_id: int, status: str, reason: str | None = None) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.patch(
                    f"{self.base_url}/users/{user_id}/status",
                    json={"status": status, "reason": reason},
                    headers=self._headers(),
                )
            )

    def update_user(self, user_id: int, payload: dict) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.patch(f"{self.base_url}/users/{user_id}", json=payload, headers=self._headers())
            )

    def create_project(self, payload: dict) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.post(f"{self.base_url}/projects", json=payload, headers=self._headers()))

    def list_projects(self, keyword: str | None = None) -> list:
        params = {"keyword": keyword} if keyword else None
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/projects", params=params, headers=self._headers()))

    def get_project(self, project_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/projects/{project_id}", headers=self._headers()))

    def update_project(self, project_id: int, payload: dict) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.patch(f"{self.base_url}/projects/{project_id}", json=payload, headers=self._headers())
            )

    def upload_document(self, fields: dict, file_name: str, file_bytes: bytes) -> dict:
        files = {"file": (file_name, file_bytes, "application/pdf")}
        with httpx.Client(timeout=120) as client:
            return self._handle(
                client.post(f"{self.base_url}/documents/upload", data=fields, files=files, headers=self._headers())
            )

    def list_documents(self, **params) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/documents", params=params, headers=self._headers()))

    def get_document(self, document_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/documents/{document_id}", headers=self._headers()))

    def delete_document(self, document_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.delete(f"{self.base_url}/documents/{document_id}", headers=self._headers()))

    def build_knowledge(self, document_id: int, requested_by: int) -> dict:
        with httpx.Client(timeout=300) as client:
            return self._handle(
                client.post(
                    f"{self.base_url}/knowledge/build",
                    json={"document_id": document_id, "requested_by": requested_by},
                    headers=self._headers(),
                )
            )

    def rebuild_knowledge(self, document_id: int, requested_by: int, reason: str | None = None) -> dict:
        with httpx.Client(timeout=300) as client:
            return self._handle(
                client.post(
                    f"{self.base_url}/knowledge/rebuild",
                    json={"document_id": document_id, "requested_by": requested_by, "reason": reason},
                    headers=self._headers(),
                )
            )

    def list_knowledge_jobs(self, **params) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/knowledge/jobs", params=params, headers=self._headers()))

    def get_knowledge_job(self, job_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/knowledge/jobs/{job_id}", headers=self._headers()))

    def search_knowledge_test(self, query_text: str, filters: dict | None = None) -> list:
        with httpx.Client(timeout=60) as client:
            return self._handle(
                client.post(
                    f"{self.base_url}/knowledge/search-test",
                    json={"query_text": query_text, "filters": filters or {}},
                    headers=self._headers(),
                )
            )

    def run_analysis(self, document_id: int, requested_by: int, memo: str | None = None) -> dict:
        with httpx.Client(timeout=300) as client:
            return self._handle(
                client.post(
                    f"{self.base_url}/analyses/run",
                    json={"document_id": document_id, "requested_by": requested_by, "memo": memo},
                    headers=self._headers(),
                )
            )

    def get_analysis_status(self, analysis_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/analyses/{analysis_id}/status", headers=self._headers()))

    def cancel_analysis(self, analysis_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.post(f"{self.base_url}/analyses/{analysis_id}/cancel", json={}, headers=self._headers())
            )

    def list_analyses(self, **params) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/analyses", params=params, headers=self._headers()))

    def get_analysis_results(self, analysis_version_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.get(
                    f"{self.base_url}/analysis-results",
                    params={"analysis_version_id": analysis_version_id},
                    headers=self._headers(),
                )
            )

    def manual_edit(self, payload: dict) -> dict:
        with httpx.Client(timeout=60) as client:
            return self._handle(
                client.post(f"{self.base_url}/analysis-results/manual-edit", json=payload, headers=self._headers())
            )

    def create_reanalysis_request(self, payload: dict) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.post(f"{self.base_url}/reanalysis-requests", json=payload, headers=self._headers())
            )

    def run_reanalysis(self, request_id: int, payload: dict) -> dict:
        with httpx.Client(timeout=300) as client:
            return self._handle(
                client.post(
                    f"{self.base_url}/reanalysis-requests/{request_id}/run",
                    json=payload,
                    headers=self._headers(),
                )
            )

    def list_analysis_versions(self, analysis_id: int) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.get(
                    f"{self.base_url}/analysis-versions",
                    params={"analysis_id": analysis_id},
                    headers=self._headers(),
                )
            )

    def get_analysis_version(self, analysis_version_id: int) -> dict:
        with httpx.Client(timeout=30) as client:
            return self._handle(
                client.get(f"{self.base_url}/analysis-versions/{analysis_version_id}", headers=self._headers())
            )

    def get_document_types(self) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/codes/document-types", headers=self._headers()))

    def get_result_types(self) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/codes/result-types", headers=self._headers()))

    def get_change_types(self) -> list:
        with httpx.Client(timeout=30) as client:
            return self._handle(client.get(f"{self.base_url}/codes/change-types", headers=self._headers()))


api = APIClient()
