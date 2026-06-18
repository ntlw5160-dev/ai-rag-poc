-- Native PostgreSQL setup (Notebook 3에서 psql -U postgres 로 1회 실행)
-- 이후: psql -h 10.11.11.13 -U rfp_user -d rfp_analysis -f rfp_analysis_schema.sql

CREATE USER rfp_user WITH PASSWORD 'change_me';
CREATE DATABASE rfp_analysis OWNER rfp_user ENCODING 'UTF8';
GRANT ALL PRIVILEGES ON DATABASE rfp_analysis TO rfp_user;
