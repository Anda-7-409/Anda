import json
import logging
import re
import secrets
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from AI import orchestrator
from Backend.models.user_tool import UserToolConfig

log = logging.getLogger("anda.user_tool_config")

_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,63}$")


def _loads(text: str, default):
    try:
        value = json.loads(text or "")
    except Exception:
        return default
    return value if isinstance(value, type(default)) else default


def _defaults() -> dict:
    return {"disabled_tools": [], "custom_tools": []}


def _default_catalog() -> dict:
    # 触发工具注册，确保默认技能清单已就绪
    from Backend.service import agent_service  # noqa: F401
    return orchestrator.TOOLS


def _row(db: Session, user_id: int, create: bool = False):
    row = db.query(UserToolConfig).filter(UserToolConfig.user_id == user_id).first()
    if not row and create:
        row = UserToolConfig(user_id=user_id)
        db.add(row)
    return row


def get_config(db: Session, user_id: int) -> dict:
    row = _row(db, user_id)
    if not row:
        return _defaults()
    return {
        "disabled_tools": _loads(row.disabled_tools, []),
        "custom_tools": _loads(row.custom_tools, []),
    }


def get_view(db: Session, user_id: int) -> dict:
    cfg = get_config(db, user_id)
    disabled = set(str(x) for x in cfg["disabled_tools"])

    defaults = []
    for name, item in _default_catalog().items():
        defaults.append({
            "name": name,
            "desc": item.get("desc", ""),
            "source": "default",
            "enabled": name not in disabled,
        })

    customs = []
    for item in cfg["custom_tools"]:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["source"] = "custom"
        entry["has_api_key"] = bool(entry.get("api_key"))
        entry.pop("api_key", None)
        customs.append(entry)

    return {"ok": True, "data": {"default_tools": defaults, "custom_tools": customs}}


def set_default_enabled(db: Session, user_id: int, name: str, enabled: bool) -> dict:
    name = (name or "").strip()
    if name not in _default_catalog():
        return {"ok": False, "message": "默认技能不存在"}
    cfg = get_config(db, user_id)
    disabled = [str(x) for x in cfg["disabled_tools"] if str(x) != name]
    if not enabled and name not in disabled:
        disabled.append(name)
    try:
        row = _row(db, user_id, create=True)
        row.disabled_tools = json.dumps(disabled, ensure_ascii=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("默认技能开关保存失败 user_id=%s tool=%s", user_id, name)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": f"{name} 已{'启用' if enabled else '禁用'}"}


def _validate_custom(data: dict, cfg: dict, current_id: str = "") -> tuple[bool, object]:
    name = str(data.get("name") or "").strip()
    desc = str(data.get("desc") or "").strip()
    endpoint = str(data.get("endpoint") or "").strip()
    method = str(data.get("method") or "POST").upper().strip()
    api_key = str(data.get("api_key") or "").strip()
    timeout = data.get("timeout", 15)

    if not _NAME_RE.match(name):
        return False, "技能名称需以字母开头，只能包含字母、数字和下划线（2~64 位）"
    if name in _default_catalog():
        return False, "技能名称不能与默认技能重名"
    for item in cfg["custom_tools"]:
        if isinstance(item, dict) and item.get("name") == name and item.get("id") != current_id:
            return False, "已有同名自定义技能"

    if not desc:
        return False, "请填写技能描述"
    if len(desc) > 1000:
        return False, "描述最多 1000 字"

    parsed = urlparse(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, "接口地址必须是合法的 http/https 地址"
    if method not in ("GET", "POST"):
        return False, "请求方式仅支持 GET 或 POST"
    if len(api_key) > 512:
        return False, "API Key 过长"

    raw_body = data.get("body_template") or {}
    if isinstance(raw_body, str):
        text = raw_body.strip()
        if not text:
            raw_body = {}
        else:
            try:
                raw_body = json.loads(text)
            except Exception:
                return False, "请求体模板必须是合法 JSON 对象"
    if not isinstance(raw_body, dict):
        return False, "请求体模板必须是 JSON 对象"

    try:
        timeout_value = float(timeout)
    except (TypeError, ValueError):
        return False, "超时时间必须是数字"
    if timeout_value < 1 or timeout_value > 60:
        return False, "超时时间需在 1~60 秒之间"

    return True, {
        "name": name,
        "desc": desc,
        "endpoint": endpoint,
        "method": method,
        "api_key": api_key,
        "body_template": raw_body,
        "timeout": int(timeout_value) if timeout_value.is_integer() else timeout_value,
        "enabled": bool(data.get("enabled", True)),
    }


def add_custom(db: Session, user_id: int, data: dict) -> dict:
    cfg = get_config(db, user_id)
    ok, cleaned = _validate_custom(data, cfg)
    if not ok:
        return {"ok": False, "message": cleaned}
    item = {"id": secrets.token_hex(8), **cleaned}
    try:
        row = _row(db, user_id, create=True)
        tools = list(cfg["custom_tools"])
        tools.append(item)
        row.custom_tools = json.dumps(tools, ensure_ascii=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("自定义技能新增失败 user_id=%s", user_id)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": f"技能 {item['name']} 已添加"}


def update_custom(db: Session, user_id: int, tool_id: str, data: dict) -> dict:
    cfg = get_config(db, user_id)
    tools = list(cfg["custom_tools"])
    index = next((i for i, item in enumerate(tools)
                  if isinstance(item, dict) and item.get("id") == tool_id), -1)
    if index < 0:
        return {"ok": False, "message": "技能不存在或不属于当前账号"}
    payload = dict(data)
    existing = tools[index]
    if not str(payload.get("api_key") or "").strip() and existing.get("api_key"):
        payload["api_key"] = existing["api_key"]
    ok, cleaned = _validate_custom(payload, cfg, current_id=tool_id)
    if not ok:
        return {"ok": False, "message": cleaned}
    try:
        tools[index] = {**tools[index], **cleaned}
        row = _row(db, user_id, create=True)
        row.custom_tools = json.dumps(tools, ensure_ascii=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("自定义技能更新失败 user_id=%s tool=%s", user_id, tool_id)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": f"技能 {cleaned['name']} 已更新"}


def set_custom_enabled(db: Session, user_id: int, tool_id: str, enabled: bool) -> dict:
    cfg = get_config(db, user_id)
    tools = list(cfg["custom_tools"])
    index = next((i for i, item in enumerate(tools)
                  if isinstance(item, dict) and item.get("id") == tool_id), -1)
    if index < 0:
        return {"ok": False, "message": "技能不存在或不属于当前账号"}
    try:
        tools[index]["enabled"] = bool(enabled)
        row = _row(db, user_id, create=True)
        row.custom_tools = json.dumps(tools, ensure_ascii=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("自定义技能开关失败 user_id=%s tool=%s", user_id, tool_id)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": f"技能已{'启用' if enabled else '禁用'}"}


def delete_custom(db: Session, user_id: int, tool_id: str) -> dict:
    cfg = get_config(db, user_id)
    tools = [item for item in cfg["custom_tools"]
             if not (isinstance(item, dict) and item.get("id") == tool_id)]
    if len(tools) == len(cfg["custom_tools"]):
        return {"ok": False, "message": "技能不存在或不属于当前账号"}
    try:
        row = _row(db, user_id, create=True)
        row.custom_tools = json.dumps(tools, ensure_ascii=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("自定义技能删除失败 user_id=%s tool=%s", user_id, tool_id)
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": "技能已删除"}
