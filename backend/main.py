import psycopg
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend import auth, catalog, imports, reports, requests
from backend.db import Db, database_error, lifespan
from backend.request_import import ImportFileError, ImportPermissionError


app = FastAPI(
    title="Техсервис API", version="0.1.0",
    description="API текущего функционала. Bearer-сессия через /auth/login. Все списки имеют SQL-пагинацию.",
    lifespan=lifespan,
)


@app.exception_handler(psycopg.Error)
async def handle_database_error(request: Request, error: psycopg.Error):
    status, detail = database_error(error)
    return JSONResponse(status_code=status, content={"detail": detail})


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, error: RequestValidationError):
    # Стандартный ответ включает input, в котором может оказаться пароль сотрудника.
    details = [{key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()]
    return JSONResponse(status_code=422, content={"detail": details})


@app.exception_handler(ImportFileError)
@app.exception_handler(ImportPermissionError)
async def handle_import_error(request: Request, error: ImportFileError | ImportPermissionError):
    status = 403 if isinstance(error, ImportPermissionError) else 422
    return JSONResponse(status_code=status, content={"detail": str(error)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# Проверяем наличие credentials до открытия подключения к БД.
app.include_router(auth.public_router)
api = APIRouter(dependencies=[Depends(auth.security)])
for router in (auth.router, requests.router, catalog.router, imports.router, reports.router):
    api.include_router(router)
app.include_router(api)


@app.get("/health/db", tags=["Авторизация"], dependencies=[Depends(auth.security), Depends(auth.current_employee)])
def database_health(db: Db):
    db.execute("SELECT 1")
    return {"status": "ok"}
