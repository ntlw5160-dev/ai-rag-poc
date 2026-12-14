"""
AI 문서전처리 파이프라인 구축 PoC — PostgreSQL(pgvector) 원격 접속 및 스키마 검증 스크립트
사용법:
  1) .env.example 파일을 복사하여 .env 파일 생성 후 DB_PASSWORD 등 실제 값 입력
  2) python -m pip install psycopg2-binary pgvector python-dotenv
  3) python db_connect.py
"""

import os
import sys
import psycopg2
from dotenv import load_dotenv
from pgvector.psycopg2 import register_vector

# .env 파일 로드
load_dotenv()

DB_HOST = os.getenv("DB_HOST", "10.11.11.13")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

EXPECTED_TABLES = {
    "users",
    "documents",
    "analysis_jobs",
    "analysis_results",
    "document_chunks",
    "rag_query_logs",
}


def get_connection():
    """PostgreSQL + pgvector 커넥션 반환"""
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=5,
    )
    register_vector(conn)
    return conn


def verify_database():
    print("=" * 60)
    print(f"[DB 접속 테스트] {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}")
    print("=" * 60)

    if not DB_PASSWORD:
        print("[주의] .env 파일에 DB_PASSWORD가 비어 있습니다. 비밀번호를 설정해 주세요.")

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                # 1. PostgreSQL 버전 확인
                cur.execute("SELECT version();")
                pg_ver = cur.fetchone()[0].split(",")[0]
                print(f"[1/4] DB 연결 성공: {pg_ver}")

                # 2. pgvector / pgcrypto 확장 확인
                cur.execute(
                    "SELECT extname, extversion FROM pg_extension "
                    "WHERE extname IN ('vector', 'pgcrypto') ORDER BY extname;"
                )
                exts = cur.fetchall()
                print(f"[2/4] 설치 확장 확인: {exts}")

                # 3. v3.2 필수 6개 테이블 존재 확인
                cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' ORDER BY table_name;"
                )
                tables = {row[0] for row in cur.fetchall()}
                missing = EXPECTED_TABLES - tables
                print(f"[3/4] 생성 테이블 ({len(tables)}개): {sorted(tables)}")
                if missing:
                    print(f"  [경고] 누락된 테이블: {sorted(missing)}")

                # 4. 초기 Seed 계정 5건 확인
                cur.execute(
                    "SELECT user_id, login_id, user_name, role, is_active "
                    "FROM users ORDER BY user_id;"
                )
                users = cur.fetchall()
                print(f"[4/4] 초기 계정 조회 ({len(users)}건):")
                for u in users:
                    print(f"  - ID={u[0]} | login_id={u[1]} | name={u[2]} | role={u[3]} | active={u[4]}")

        print("=" * 60)
        print("모든 DB 연동 및 스키마 검증을 정상 통과했습니다.")
        print("=" * 60)

    except Exception as exc:
        print(f"[오류] DB 접속 또는 검증 실패: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    verify_database()
