from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .errors import ServiceError


def install_basic_error_handlers(app: FastAPI):
    @app.exception_handler(ServiceError)
    async def service_error(_: Request, error: ServiceError):
        return JSONResponse(
            status_code=error.status_code,
            content={"code": error.code, "message": error.message, "details": []},
            headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"}
            if error.status_code == 401
            else {"Cache-Control": "no-store"},
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_: Request, error: SQLAlchemyError):
        # Never return a DSN, SQL statement, password hash or submitted values.
        return JSONResponse(
            status_code=503,
            content={
                "code": "database_unavailable",
                "message": "Database request failed.",
                "details": [],
            },
            headers={"Cache-Control": "no-store"},
        )


def no_store(response: Response):
    response.headers["Cache-Control"] = "no-store"
