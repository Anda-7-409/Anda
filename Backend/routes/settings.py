import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from Backend.database import get_db
from Backend.service import (auth_service, schedule_config_service, user_knowledge_service,
                             user_model_config_service, user_tool_config_service)
from Backend.test.test_model_ability import ABILITIES, stream_test

router = APIRouter()


class SaveModelsRequest(BaseModel):
    models: List[Dict[str, Any]]
    env_values: Dict[str, str] = {}


class CostSensitivityRequest(BaseModel):
    sensitivity: int = 0


class AbilityTestRequest(BaseModel):
    model_id: str = ""
    model_name: str
    endpoint: str
    api_key: str = ""
    api_key_env: str = ""
    abilities: List[str]
    timeout: float = 90
    full: bool = False   # 全量回放：按原始能力实验跑完整个题库，耗时与 Token 明显增加


class ScheduleConfigRequest(BaseModel):
    slot_times: Optional[List[Dict[str, str]]] = None
    group_mode: str = "2"
    custom_groups: str = ""
    display: Dict[str, bool] = {}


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


@router.get("/cost-sensitivity")
def get_cost_sensitivity(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    return _ok(data=user_model_config_service.get_cost_sensitivity_config(db, user.id))


@router.post("/cost-sensitivity")
def save_cost_sensitivity(
    req: CostSensitivityRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = user_model_config_service.set_cost_sensitivity(db, user.id, req.sensitivity)
    if not result["ok"]:
        return _fail(result["message"])
    return _ok(result["message"], result["data"])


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


@router.post("/models/ability-test")
def ability_test(
    req: AbilityTestRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    """流式能力测试：SSE 逐条返回当前进度，最后一条 done 带权重结果。

    API Key 仅随本次请求内存传递，不落库、不回显、不写日志。
    """
    if not req.endpoint.startswith(("http://", "https://")):
        return _fail("endpoint 必须是 http/https 地址")
    abilities = [a for a in req.abilities if a in ABILITIES]
    if not abilities:
        return _fail("请至少选择一项可测试的能力")
    api_key = req.api_key
    if not api_key and req.api_key_env:
        saved = user_model_config_service.get_config(db, user.id).get("api_keys") or {}
        api_key = str(saved.get(req.api_key_env) or "")
    model = {
        "model_id": req.model_id or req.model_name,
        "model_name": req.model_name,
        "endpoint": req.endpoint,
        "api_key": api_key,
        "api_key_env": req.api_key_env,
        "timeout": max(5, min(req.timeout, 300)),
        "extra_body": {},
    }

    def generate():
        try:
            for event in stream_test(model, abilities, full=req.full):
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        except Exception as exc:  # noqa: BLE001
            error = {"type": "error", "message": str(exc)[:200]}
            yield "data: " + json.dumps(error, ensure_ascii=False) + "\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.get("/schedule-config")
def get_schedule_config(user=Depends(auth_service.get_current_user), db: Session = Depends(get_db)):
    config = schedule_config_service.get_config(db, user.id)
    config["groups"] = schedule_config_service.groups_of(config)
    return _ok(data=config)


@router.put("/schedule-config")
def save_schedule_config(
    req: ScheduleConfigRequest,
    user=Depends(auth_service.get_current_user),
    db: Session = Depends(get_db),
):
    result = schedule_config_service.save_config(db, user.id, req.model_dump())
    if not result["ok"]:
        return _fail(result["message"])
    config = result["data"]
    config["groups"] = schedule_config_service.groups_of(config)
    return _ok("课表显示设置已保存", config)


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
