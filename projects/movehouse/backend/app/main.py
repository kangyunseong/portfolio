"""Recruiter showcase entry point, added in December 2026; not the original UI server."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.core.http import install_basic_error_handlers
from app.domains.router import router

app = FastAPI(
    title="MoveHouse backend showcase",
    description="합성 자료로 통합 저장·버전 충돌·저장 공간 재계산을 확인하는 공개용 사본. 외부 AI 호출은 차단한다.",
)
app.include_router(router)
install_basic_error_handlers(app)
WEB = Path(__file__).resolve().parents[1] / "demo"
app.mount("/demo-assets", StaticFiles(directory=WEB), name="demo-assets")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(WEB / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "mode": "synthetic-showcase", "external_ai": "disabled"}
