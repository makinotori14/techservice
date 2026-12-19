import psycopg
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend import auth, catalog, imports, reports, requests
from backend.db import Db, database_error


app = FastAPI(
    title="Техсервис API", version="0.1.0",
    description="API текущего функционала. Bearer-сессия через /auth/login или HTTP Basic. Все списки имеют SQL-пагинацию.",
)


@app.middleware("http")
async def protect_browser_writes(request: Request, call_next):
    # Basic credentials могут кешироваться браузером: чужой сайт не должен
    # инициировать запись через простую HTML-форму. CORS пока не включён.
    origin = request.headers.get("origin")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin:
        own_origin = f"{request.url.scheme}://{request.url.netloc}"
        if origin.rstrip("/") != own_origin:
            return JSONResponse(status_code=403, content={"detail": "Запросы на запись с другого сайта запрещены."})
    return await call_next(request)


@app.exception_handler(psycopg.Error)
async def handle_database_error(request: Request, error: psycopg.Error):
    status, detail = database_error(error)
    return JSONResponse(status_code=status, content={"detail": detail})


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, error: RequestValidationError):
    # Стандартный ответ включает input, в котором может оказаться пароль сотрудника.
    details = [{key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()]
    return JSONResponse(status_code=422, content={"detail": details})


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
