import os
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
_ENV_FILE = _BACKEND_ROOT / ".env"
_LOCAL_DATA_ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local")) / "RFP-Analysis-System"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
    )

    database_url: str = "postgresql+psycopg2://rfp_user:change_me@10.11.11.13:5432/rfp_analysis"
    secret_key: str = "rfp-poc-secret-change-in-production"
    access_token_expire_minutes: int = 43200
    # Keep user-uploaded RFP files outside the Git working tree.
    upload_dir: str = str(_LOCAL_DATA_ROOT / "uploads")
    max_upload_mb: int = 200
    cors_origins: str = "http://10.11.11.13:8501,http://localhost:8501"
    ollama_base_url: str = "http://10.11.11.12:11434"
    ollama_model: str = "qwen3:8b"
    ollama_embedding_model: str = Field(
        default="bge-m3",
        validation_alias=AliasChoices("OLLAMA_EMBEDDING_MODEL", "EMBEDDING_MODEL"),
    )
    ollama_embedding_timeout_seconds: int = Field(
        default=120,
        validation_alias=AliasChoices("OLLAMA_EMBEDDING_TIMEOUT_SECONDS", "EMBEDDING_TIMEOUT_SECONDS"),
    )
    chroma_enabled: bool = True
    chroma_mode: str = "http"
    chroma_host: str = "10.11.11.13"
    chroma_port: int = 8001
    chroma_http_timeout_seconds: int = 3
    chroma_collection_name: str = "rfp_knowledge_chunks"
    chroma_persist_dir: str = str(_LOCAL_DATA_ROOT / "chroma")
    # CPU-only notebooks use a compact prompt and response budget.
    ollama_timeout_seconds: int = 900
    ollama_num_predict: int = 1800
    ollama_num_ctx: int = 8192
    analysis_max_chars: int = 8000
    knowledge_chunk_size: int = 800
    knowledge_chunk_overlap: int = 100
    knowledge_context_max_chars: int = 4000
    cross_project_knowledge_enabled: bool = True
    use_mock_llm: bool = False
    nara_api_key: str = ""
    nara_api_base_url: str = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService"
    nara_result_api_key: str = ""
    nara_result_api_base_url: str = "https://apis.data.go.kr/1230000/as/ScsbidInfoService"
    nara_api_timeout_seconds: int = 60
    nara_api_page_size: int = 999
    nara_api_max_scan_pages: int = 30
    nara_api_company_scan_pages: int = 3
    nara_api_parallel_workers: int = 8
    nara_bid_search_cache_ttl_seconds: int = 300
    nara_demand_history_cache_ttl_seconds: int = 86400
    nara_result_company_history_cache_ttl_seconds: int = 86400
    nara_result_participant_search_limit: int = 1000

    # GraphDB V2 procurement history collection
    data_go_kr_service_key: str = ""
    procurement_start_month: str = "2022-01"
    procurement_end_month: str = "2025-12"
    procurement_target_agency_code: str = "B550928"
    procurement_target_agency_name: str = "국민건강보험공단"
    procurement_analysis_agency_names: str = (
        "국민건강보험공단,국립공원공단,대한석탄공사,"
        "행정안전부 국립과학수사연구원,건강보험심사평가원"
    )
    procurement_our_company_bizno: str = ""
    procurement_tracked_supplier_names: str = (
        "굿모닝아이텍(주),나무기술,타임게이트,오픈베이스,"
        "(주)글로벌텔레콤,씨엠티정보통신(주)"
    )
    procurement_business_types: str = "물품,공사,용역"
    procurement_page_size: int = 100
    procurement_max_retries: int = 3
    procurement_parallel_workers: int = 3
    procurement_enrichment_workers: int = 1
    procurement_enrichment_page_size: int = 100
    procurement_enrichment_request_interval_seconds: float = 0.35
    procurement_user_info_base_url: str = "https://apis.data.go.kr/1230000/ao/UsrInfoService02"
    procurement_embedding_model: str = "qwen3-embedding:0.6b"
    procurement_embedding_batch_size: int = 16
    procurement_vector_index_name: str = "bid_notice_qwen3_embedding_v1"
    procurement_fulltext_index_name: str = "bid_notice_fulltext_v1"
    procurement_reranker_enabled: bool = True
    procurement_reranker_model: str = "Qwen/Qwen3-Reranker-0.6B"
    procurement_reranker_base_url: str = "http://127.0.0.1:8004"
    procurement_reranker_timeout_seconds: int = 300
    procurement_reranker_candidates: int = 12
    procurement_analysis_top_k: int = 10

    # Neo4j Community Server on Notebook 4
    neo4j_uri: str = "bolt://10.11.11.14:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"

    @field_validator("use_mock_llm", mode="before")
    @classmethod
    def parse_use_mock_llm(cls, value):
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    @field_validator("procurement_reranker_enabled", mode="before")
    @classmethod
    def parse_procurement_reranker_enabled(cls, value):
        if isinstance(value, bool):
            return value
        if value is None:
            return True
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)


settings = Settings()
ENV_FILE_PATH = str(_ENV_FILE)
