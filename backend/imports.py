from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app.request_import import (
    ImportFileError, ImportPermissionError, MAX_FILE_BYTES, import_requests, parse_csv,
)
from backend.auth import Dispatcher
from backend.db import Db
from backend.schemas import ImportPreview, ImportResult, Pagination


router = APIRouter(prefix="/imports/requests", tags=["Импорт заявок"])
TEMPLATE = Path(__file__).resolve().parent.parent / "data" / "requests_example.csv"


def read_csv(file):
    try:
        return parse_csv(file.file.read(MAX_FILE_BYTES + 1))
    except ImportFileError as error:
        status = 413 if file.size and file.size > MAX_FILE_BYTES else 422
        raise HTTPException(status, str(error)) from None


@router.get("/template", response_class=FileResponse)
def download_template(employee: Dispatcher):
    return FileResponse(TEMPLATE, media_type="text/csv", filename="requests_example.csv")


@router.post("/preview", response_model=ImportPreview)
def preview_import(file: UploadFile, employee: Dispatcher, pagination: Annotated[Pagination, Query()]):
    rows = read_csv(file)
    start = (pagination.page - 1) * pagination.page_size
    return {"total": len(rows), "rows": [
        {"line": row.line, "data": row.data, "error": row.error}
        for row in rows[start:start + pagination.page_size]
    ]}


@router.post("", response_model=ImportResult)
def run_import(file: UploadFile, db: Db, employee: Dispatcher):
    rows = read_csv(file)
    try:
        # Импорт повторно проверяет и блокирует диспетчера в текущей транзакции.
        return import_requests(db, rows, employee.employee_id, employee.email)
    except ImportPermissionError as error:
        raise HTTPException(403, str(error)) from None
    except ImportFileError as error:
        raise HTTPException(422, str(error)) from None
