from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from Backend.database import get_db
from Backend.service import auth_service, user_knowledge_service, user_model_config_service, user_tool_config_service

router = APIRouter()


class SaveModelsRequest(BaseModel):
    models: List[Dict[str, Any]]
    env_values: Dict[str, str] = {}


class KnowledgeEntryRequest(BaseModel):
    title: str
    content: str


class SystemKnowledgeRequest(BaseModel):
    enabled: bool


class ToolEnabledRequest(BaseModel):
    enabled: bool


class CustomToolRequest(BaseModel):
    name: str
    desc: str
    endpoint: str
    method: str = "POST"
    api_key: str = ""
    body_template: Any = {}
    timeout: float = 15
    enabled: bool = True


def _ok(message="ok", data=None):
    return {"code": 0, "message": message, "data": data}


def _fail(message, status=400):
    return JSONResponse(status_code=status, content={"code": 1, "message": message, "data": None})


@router.get("/models")
def get_models(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    # 只读写当前用户的配置；返回给前端的 API Key 只有“是否已配置”标记
    result = user_model_config_service.get_view(db, user.id)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(data=result["data"])


@router.post("/models/save")
def save_models(
    req: SaveModelsRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_model_config_service.save_config(db, user.id, req.models, req.env_values)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], result.get("data") or user_model_config_service.get_view(db, user.id).get("data"))


@router.post("/models/probe")
def probe_models(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    # 手动触发一次可用性检测；后台定时探活已停用
    result = user_model_config_service.probe_models(db, user.id)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], result.get("data"))


@router.get("/knowledge")
def get_knowledge(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    result = user_knowledge_service.get_view(db, user.id)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(data=result["data"])


@router.post("/knowledge/system")
def set_system_knowledge(
    req: SystemKnowledgeRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_knowledge_service.set_system_enabled(db, user.id, req.enabled)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_knowledge_service.get_view(db, user.id).get("data"))


@router.post("/knowledge/entries")
def add_knowledge_entry(
    req: KnowledgeEntryRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_knowledge_service.add_entry(db, user.id, req.title, req.content)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_knowledge_service.get_view(db, user.id).get("data"))


@router.delete("/knowledge/entries/{entry_id}")
def delete_knowledge_entry(
    entry_id: int,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_knowledge_service.delete_entry(db, user.id, entry_id)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_knowledge_service.get_view(db, user.id).get("data"))


@router.get("/tools")
def get_tools(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    result = user_tool_config_service.get_view(db, user.id)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(data=result["data"])


@router.post("/tools/default/{name}/toggle")
def toggle_default_tool(
    name: str,
    req: ToolEnabledRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_tool_config_service.set_default_enabled(db, user.id, name, req.enabled)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_tool_config_service.get_view(db, user.id).get("data"))


@router.post("/tools/custom")
def add_custom_tool(
    req: CustomToolRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_tool_config_service.add_custom(db, user.id, req.model_dump())
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_tool_config_service.get_view(db, user.id).get("data"))


@router.put("/tools/custom/{tool_id}")
def update_custom_tool(
    tool_id: str,
    req: CustomToolRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_tool_config_service.update_custom(db, user.id, tool_id, req.model_dump())
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_tool_config_service.get_view(db, user.id).get("data"))


@router.post("/tools/custom/{tool_id}/toggle")
def toggle_custom_tool(
    tool_id: str,
    req: ToolEnabledRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_tool_config_service.set_custom_enabled(db, user.id, tool_id, req.enabled)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_tool_config_service.get_view(db, user.id).get("data"))


@router.delete("/tools/custom/{tool_id}")
def delete_custom_tool(
    tool_id: str,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_tool_config_service.delete_custom(db, user.id, tool_id)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], user_tool_config_service.get_view(db, user.id).get("data"))
