from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from Backend.database import get_db
from Backend.service import auth_service, stats_service

router = APIRouter()


def _ok(data):
    return {"code": 0, "message": "ok", "data": data}


def _forbidden():
    return JSONResponse(status_code=403, content={
        "code": 1, "message": "仅管理员可以查看统计数据", "data": None})


@router.get("/accessible")
def accessible(user=Depends(auth_service.get_current_user)):
    # 给前端判断是否展示统计入口用；真正的鉴权仍在 /summary 做一次
    return _ok({"is_admin": auth_service.is_admin(user)})


@router.get("/summary")
def summary(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    if not auth_service.is_admin(user):
        return _forbidden()
    return _ok(stats_service.summary(db))
