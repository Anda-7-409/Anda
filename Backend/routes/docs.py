from typing import Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from Backend.database import get_db
from Backend.service import auth_service, doc_service

router = APIRouter()


def _ok(message="ok", data=None):
    return {"code": 0, "message": message, "data": data}


def _fail(message, status=400):
    return JSONResponse(status_code=status, content={"code": 1, "message": message, "data": None})


def _authenticated(authorization: Optional[str], db: Session) -> bool:
    return auth_service.resolve_session_user(db, authorization) is not None


@router.get("")
def list_docs(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    result = doc_service.list_docs(_authenticated(authorization, db))
    if not result["ok"]:
        return _fail(result["message"], result.get("status", 400))
    return _ok(data=result["data"])


@router.get("/{slug}")
def get_doc(
    slug: str,
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    result = doc_service.get_doc(slug, _authenticated(authorization, db))
    if not result["ok"]:
        return _fail(result["message"], result.get("status", 400))
    return _ok(data=result["data"])
