import json
import logging
import os
from datetime import datetime

from sqlalchemy.orm import Session

from Backend.models.model_config import UserModelConfig
from Backend.service import model_config_service

log = logging.getLogger("anda.user_model_config")


def _loads(text: str, default):
    try:
        value = json.loads(text or "")
    except Exception:
        return default
    return value if isinstance(value, type(default)) else default


def _defaults() -> dict:
    return {
        "disabled_models": [], "weight_overrides": {}, "custom_models": [], "api_keys": {},
        "probe_state": {}, "calling_times": {}, "probed_at": None,
        "cost_sensitivity": 0, "cost_survey_done": False,
    }


def get_config(db: Session, user_id: int) -> dict:
    row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
    if not row:
        return _defaults()
    return {
        "disabled_models": _loads(row.disabled_models, []),
        "weight_overrides": _loads(row.weight_overrides, {}),
        "custom_models": _loads(row.custom_models, []),
        # 演示项目按用户保存在本地数据库；生产环境应替换为加密存储
        "api_keys": _loads(row.api_keys, {}),
        "probe_state": _loads(row.probe_state, {}),
        "calling_times": _loads(row.calling_times, {}),
        "probed_at": row.probed_at,
        "cost_sensitivity": _clamp_sensitivity(row.cost_sensitivity),
        "cost_survey_done": bool(row.cost_survey_done),
    }


def _clamp_sensitivity(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, n))


def get_cost_sensitivity_config(db: Session, user_id: int) -> dict:
    row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
    return {
        "cost_sensitivity": _clamp_sensitivity(row.cost_sensitivity) if row else 0,
        "survey_done": bool(row.cost_survey_done) if row else False,
    }


def set_cost_sensitivity(db: Session, user_id: int, sensitivity) -> dict:
    value = _clamp_sensitivity(sensitivity)
    row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
    if not row:
        row = UserModelConfig(user_id=user_id, disabled_models="[]", weight_overrides="{}",
                              custom_models="[]", api_keys="{}", probe_state="{}",
                              calling_times="{}", cost_sensitivity=value,
                              cost_survey_done=True)
        db.add(row)
    else:
        row.cost_sensitivity = value
        row.cost_survey_done = True
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("成本敏感度保存失败 user_id=%s", user_id)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": "成本敏感度已保存",
            "data": {"cost_sensitivity": value, "survey_done": True}}


def get_view(db: Session, user_id: int) -> dict:
    base_view = model_config_service.get_view()
    if not base_view["ok"]:
        return base_view

    cfg = get_config(db, user_id)
    disabled = set(str(x) for x in cfg["disabled_models"])
    overrides = cfg["weight_overrides"] or {}
    custom_models = cfg["custom_models"] or []
    user_keys = cfg["api_keys"] or {}

    models = []
    for base in base_view["data"]["models"]:
        item = dict(base)
        mid = item["model_id"]
        item["custom"] = False
        base_enabled = bool(base.get("enabled", True))
        item["enabled"] = base_enabled and mid not in disabled
        weights = dict(item.get("ability_weights") or {})
        weights.update(overrides.get(mid) or {})
        item["ability_weights"] = weights
        models.append(item)

    for custom in custom_models:
        item = dict(custom)
        mid = item.get("model_id")
        if not mid:
            continue
        item["custom"] = True
        item["enabled"] = bool(item.get("enabled", True))
        weights = dict(item.get("ability_weights") or {})
        weights.update(overrides.get(mid) or {})
        item["ability_weights"] = weights
        models.append(item)

    api_keys = []
    seen = set()
    for key_item in base_view["data"]["api_keys"]:
        entry = dict(key_item)
        env_key = entry["env_key"]
        seen.add(env_key)
        entry["configured"] = bool(user_keys.get(env_key) or os.getenv(env_key))
        api_keys.append(entry)
    for custom in custom_models:
        env_key = (custom.get("api_key_env") or "").strip()
        if not env_key or env_key in seen:
            continue
        seen.add(env_key)
        api_keys.append({
            "env_key": env_key,
            "label": f"自定义模型 · {custom.get('model_id', env_key)}",
            "configured": bool(user_keys.get(env_key) or os.getenv(env_key)),
            "custom": True,
        })

    abilities = sorted(set(base_view["data"]["abilities"]) | {
        key for model in models for key in model.get("ability_weights", {})
    })

    return {"ok": True, "data": {
        "models": models,
        "api_keys": api_keys,
        "abilities": abilities,
        "quality_weight": base_view["data"].get("quality_weight", 0.87),
        "speed_weight": base_view["data"].get("speed_weight", 0.13),
        "probe": {
            "checked_at": cfg.get("probed_at").isoformat() if cfg.get("probed_at") else None,
            "results": cfg.get("probe_state") or {},
        },
    }}


def save_config(db: Session, user_id: int, models, api_keys=None) -> dict:
    ok, cleaned_models = model_config_service._validate_models(models)
    if not ok:
        return {"ok": False, "message": cleaned_models}

    ok, cleaned_keys = model_config_service._validate_env_values(api_keys)
    if not ok:
        return {"ok": False, "message": cleaned_keys}

    base_view = model_config_service.get_view()
    if not base_view["ok"]:
        return base_view
    base_ids = {m["model_id"] for m in base_view["data"]["models"]}

    disabled_models = [
        m["model_id"] for m in cleaned_models
        if m["model_id"] in base_ids and not m["enabled"]
    ]
    custom_models = [
        m for m in cleaned_models
        if m.get("custom") or m["model_id"] not in base_ids
    ]
    weight_overrides = {
        m["model_id"]: m["ability_weights"] for m in cleaned_models
    }

    current = get_config(db, user_id)
    stored_keys = dict(current["api_keys"] or {})

    # 删除自定义模型时，清理只属于该模型的密钥；内置服务密钥和无关键项保留
    old_custom_keys = {
        m.get("api_key_env") for m in (current.get("custom_models") or [])
        if isinstance(m, dict) and m.get("api_key_env")
    }
    new_custom_keys = {m.get("api_key_env") for m in custom_models if m.get("api_key_env")}
    builtin_keys = {item["env_key"] for item in model_config_service.API_KEY_FIELDS}
    for env_key in old_custom_keys - new_custom_keys:
        if env_key not in builtin_keys:
            stored_keys.pop(env_key, None)

    for env_key, value in cleaned_keys.items():
        if value:
            stored_keys[env_key] = value
        else:
            stored_keys.pop(env_key, None)

    row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
    need_initial_probe = row is None or not row.probed_at

    try:
        if not row:
            row = UserModelConfig(user_id=user_id)
            db.add(row)
        row.disabled_models = json.dumps(disabled_models, ensure_ascii=False)
        row.weight_overrides = json.dumps(weight_overrides, ensure_ascii=False)
        row.custom_models = json.dumps(custom_models, ensure_ascii=False)
        row.api_keys = json.dumps(stored_keys, ensure_ascii=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("用户模型配置保存失败 user_id=%s (╯°□°）╯︵ ┻━┻", user_id)
        return {"ok": False, "message": f"模型配置保存失败：{exc}"}

    log.info("用户模型配置已保存 user_id=%s（模型 %d 个，自定义 %d 个）",
             user_id, len(cleaned_models), len(custom_models))

    message = "模型配置已保存，仅对当前账号生效"
    if need_initial_probe:
        probed = probe_models(db, user_id)
        if probed["ok"]:
            message += "；已完成首次可用性检测"
        else:
            message += "；首次可用性检测失败：" + probed["message"]

    return {"ok": True, "message": message, "data": get_view(db, user_id).get("data")}


def probe_models(db: Session, user_id: int) -> dict:
    """按用户当前配置做一次可用性检测，并保存结果用于排序。"""
    from AI import model_router

    cfg = get_config(db, user_id)
    context_token = model_router.set_user_context(cfg)
    try:
        results = model_router.probe_down()
    except Exception as exc:
        log.exception("模型可用性检测失败 user_id=%s (＞﹏＜)", user_id)
        return {"ok": False, "message": f"检测失败：{exc}"}
    finally:
        model_router.reset_user_context(context_token)

    try:
        row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
        if not row:
            row = UserModelConfig(user_id=user_id)
            db.add(row)
            row.disabled_models = json.dumps(cfg["disabled_models"], ensure_ascii=False)
            row.weight_overrides = json.dumps(cfg["weight_overrides"], ensure_ascii=False)
            row.custom_models = json.dumps(cfg["custom_models"], ensure_ascii=False)
            row.api_keys = json.dumps(cfg["api_keys"], ensure_ascii=False)
        row.probe_state = json.dumps(results, ensure_ascii=False)
        row.calling_times = json.dumps(
            {mid: item.get("score", 0) for mid, item in results.items()},
            ensure_ascii=False,
        )
        row.probed_at = datetime.utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("模型检测结果保存失败 user_id=%s (╯°□°）╯︵ ┻━┻", user_id)
        return {"ok": False, "message": f"检测结果保存失败：{exc}"}

    ok_count = sum(1 for item in results.values() if item.get("ok"))
    summary = f"检测完成：{ok_count}/{len(results)} 个模型可用"
    if not results:
        summary = "检测完成：当前没有启用且配置了 Key 的可检测模型"
    log.info("模型可用性检测完成 user_id=%s -> %s", user_id, summary)
    return {"ok": True, "message": summary, "data": get_view(db, user_id).get("data")}
