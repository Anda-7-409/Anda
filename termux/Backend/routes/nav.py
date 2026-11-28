from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from Backend.models.user import User
from Backend.service import auth_service, nav_service

router = APIRouter()


class LocationIn(BaseModel):
    lng: float = Field(..., ge=-180, le=180)
    lat: float = Field(..., ge=-90, le=90)
    accuracy: float = Field(default=0, ge=0)
    coord_type: str = Field(default="wgs84", pattern="^(wgs84|gcj02)$")


class OriginIn(LocationIn):
    pass


class PlanIn(BaseModel):
    target: str = Field(..., min_length=1, max_length=100)
    mode: str = Field(default="walk", pattern="^(walk|ride|riding|drive|bus)$")
    origin: Optional[OriginIn] = None


def _ok(data):
    return {"code": 0, "message": "ok", "data": data}


def _fail(message: str):
    return JSONResponse(status_code=400, content={"code": 1, "message": message, "data": None})


@router.post("/location")
def report_location(req: LocationIn, user: User = Depends(auth_service.get_current_user)):
    nav_service.update_location(user.id, req.lng, req.lat,
                                accuracy=req.accuracy, coord_type=req.coord_type)
    return _ok({"saved": True})


@router.post("/plan")
def plan(req: PlanIn, user: User = Depends(auth_service.get_current_user)):
    origin = ""
    coord_type = "gcj02"
    if req.origin:
        origin = f"{req.origin.lng},{req.origin.lat}"
        coord_type = req.origin.coord_type
    result = nav_service.plan(user.id, req.target, req.mode,
                              origin=origin, coord_type=coord_type)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["data"])
