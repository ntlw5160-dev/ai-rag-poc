-- Add proposal decision-oriented result sections and structured section items.
-- Run against an existing rfp_analysis PostgreSQL database when applying the
-- Proposal Experience Intelligence result layout.

BEGIN;

INSERT INTO result_types (result_type_code, type_name, description) VALUES
    ('REPORT', '제안검토 종합 리포트', 'RFP 원문과 지식화된 경험 자산을 종합한 제안 착수 판단 리포트'),
    ('BIZ',   '사업 판단',   '사업명, 예산, 기간, 목적, 계약/입찰 방식 등 제안 의사결정 핵심 정보'),
    ('ELIG',  '참여 조건',   '참가자격, 공동수급, 실적, 인증/면허, 하도급, 제안 제한사항'),
    ('REQ',   '요구사항',    '기능, 장비, 보안, 성능, 운영, 유지보수, 프로젝트관리 요구사항'),
    ('GUIDE', '제안 전략',   '요구사항·평가·경험 자산 기반 제안 대응 전략'),
    ('EVAL',  '평가 대응',   '평가항목, 배점, 고득점 포인트, 감점 위험'),
    ('DOC',   '제출 체크',   '제출서류, 제출방식, 일정, 발표, 질의응답, 가격입찰, 산출물'),
    ('RISK',  '리스크',      '리스크, 제약 조건, 계약상 불리 조건, 확인 필요 사항')
ON CONFLICT (result_type_code) DO UPDATE SET
    type_name = EXCLUDED.type_name,
    description = EXCLUDED.description;

CREATE TABLE IF NOT EXISTS rfp_decision_items (
    decision_item_id BIGSERIAL PRIMARY KEY,
    analysis_version_id BIGINT NOT NULL REFERENCES analysis_versions (analysis_version_id) ON DELETE CASCADE,
    section_code VARCHAR(20) NOT NULL,
    section_name VARCHAR(100) NOT NULL,
    item_title VARCHAR(500) NOT NULL,
    item_summary TEXT,
    source_anchor VARCHAR(200),
    metadata_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rfp_decision_items_version ON rfp_decision_items (analysis_version_id);
CREATE INDEX IF NOT EXISTS idx_rfp_decision_items_section ON rfp_decision_items (section_code);

COMMIT;
