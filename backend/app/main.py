from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.config import settings
from app.database import SessionLocal
from app.models import User
from app.routers import analyses, auth, codes, documents, knowledge, projects, prompts, results, users
from app.services.file_storage import ensure_upload_dir


def seed_admin_user() -> None:
    db: Session = SessionLocal()
    try:
        if db.query(User).filter(User.username == "admin").first():
            return
        admin = User(
            username="admin",
            password_hash=hash_password("admin123"),
            name="관리자",
            email="admin@example.com",
            phone="010-0000-0000",
            role="ADMIN",
            status="APPROVED",
        )
        db.add(admin)
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_upload_dir()
    seed_admin_user()
    yield


app = FastAPI(title="RFP Analysis API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(projects.router)
app.include_router(documents.router)
app.include_router(knowledge.router)
app.include_router(analyses.router)
app.include_router(results.router_results)
app.include_router(results.router_versions)
app.include_router(results.router_reanalysis)
app.include_router(codes.router)
app.include_router(prompts.router)


@app.get("/health")
def health():
    return {"status": "ok"}
