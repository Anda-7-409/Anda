from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from Backend.database import get_db
from Backend.service import auth_service, user_privacy_service

router = APIRouter()


class ConsentRequest(BaseModel):
    # 逐项可选：不传表示保持原状；mark_decided 供首用弹窗记录“已询问过”
    stats: Optional[bool] = None
    search: Optional[bool] = None
    degrade: Optional[bool] = None
    guidance: Optional[bool] = None
    mark_decided: bool = False


def _ok(message="ok", data=None):
    return {"code": 0, "message": message, "data": data}


def _fail(message, status=400):
    return JSONResponse(status_code=status, content={"code": 1, "message": message, "data": None})


@router.get("/config")
def get_config(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    return _ok(data=user_privacy_service.get_config(db, user.id))


@router.post("/consent")
def consent(req: ConsentRequest,
            user=Depends(auth_service.get_current_user),
            db: Session = Depends(get_db)):
    result = user_privacy_service.set_flags(
        db, user.id, stats=req.stats, search=req.search, degrade=req.degrade,
        guidance=req.guidance, mark_decided=req.mark_decided)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], result.get("data"))
