from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class DocumentType(Base):
    __tablename__ = "document_types"
    document_type_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    type_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class ResultType(Base):
    __tablename__ = "result_types"
    result_type_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    type_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class ChangeType(Base):
    __tablename__ = "change_types"
    change_type_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    type_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class User(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20))
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="USER")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="APPROVED")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Project(Base):
    __tablename__ = "projects"
    project_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    documents: Mapped[list["Document"]] = relationship(back_populates="project")


class Document(Base):
    __tablename__ = "documents"
    document_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_type_code: Mapped[str] = mapped_column(String(20), ForeignKey("document_types.document_type_code"), nullable=False)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("projects.project_id"), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    original_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False, default="application/pdf")
    uploader_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    description: Mapped[str | None] = mapped_column(Text)
    project: Mapped["Project"] = relationship(back_populates="documents")


class Analysis(Base):
    __tablename__ = "analyses"
    analysis_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("documents.document_id"), nullable=False)
    requested_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    memo: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    versions: Mapped[list["AnalysisVersion"]] = relationship(back_populates="analysis", cascade="all, delete-orphan")


class AnalysisVersion(Base):
    __tablename__ = "analysis_versions"
    __table_args__ = (UniqueConstraint("analysis_id", "version_no"),)
    analysis_version_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("analyses.analysis_id", ondelete="CASCADE"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    change_type_code: Mapped[str] = mapped_column(String(20), ForeignKey("change_types.change_type_code"), nullable=False)
    change_reason: Mapped[str | None] = mapped_column(Text)
    version_memo: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    analysis: Mapped["Analysis"] = relationship(back_populates="versions")
    results: Mapped[list["AnalysisResult"]] = relationship(back_populates="version", cascade="all, delete-orphan")


class AnalysisResult(Base):
    __tablename__ = "analysis_results"
    __table_args__ = (UniqueConstraint("analysis_version_id", "result_type_code"),)
    analysis_result_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    analysis_version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("analysis_versions.analysis_version_id", ondelete="CASCADE"), nullable=False)
    result_type_code: Mapped[str] = mapped_column(String(20), ForeignKey("result_types.result_type_code"), nullable=False)
    result_html: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped["AnalysisVersion"] = relationship(back_populates="results")


class ReanalysisRequest(Base):
    __tablename__ = "reanalysis_requests"
    request_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("analyses.analysis_id"), nullable=False)
    requested_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")


class KnowledgeJob(Base):
    __tablename__ = "knowledge_jobs"
    knowledge_job_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("documents.document_id"), nullable=False)
    requested_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    embedding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    chunks: Mapped[list["KnowledgeChunk"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (UniqueConstraint("knowledge_job_id", "chunk_no"),)
    chunk_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    knowledge_job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("knowledge_jobs.knowledge_job_id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("documents.document_id"), nullable=False)
    chunk_no: Mapped[int] = mapped_column(Integer, nullable=False)
    page_no: Mapped[int | None] = mapped_column(Integer)
    section_title: Mapped[str | None] = mapped_column(String(500))
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    job: Mapped["KnowledgeJob"] = relationship(back_populates="chunks")
    embedding: Mapped["VectorEmbedding | None"] = relationship(back_populates="chunk", uselist=False)


class VectorEmbedding(Base):
    __tablename__ = "vector_embeddings"
    embedding_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chunk_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("knowledge_chunks.chunk_id", ondelete="CASCADE"), unique=True, nullable=False)
    vector_id: Mapped[str] = mapped_column(String(255), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    vector_store_name: Mapped[str] = mapped_column(String(100), nullable=False, default="chroma")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    chunk: Mapped["KnowledgeChunk"] = relationship(back_populates="embedding")


class RagSearchLog(Base):
    __tablename__ = "rag_search_logs"
    rag_search_log_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("analyses.analysis_id"), nullable=False)
    chunk_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("knowledge_chunks.chunk_id"), nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    similarity_score: Mapped[float | None] = mapped_column(Numeric(10, 8))
    rank_no: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SystemPrompt(Base):
    __tablename__ = "system_prompts"
    prompt_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    result_type_code: Mapped[str] = mapped_column(String(20), ForeignKey("result_types.result_type_code"), nullable=False)
    prompt_title: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_content: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
