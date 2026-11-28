import json
import os
import re
from urllib.parse import urlparse

from Backend.config import Base_Dir

MODELS_PATH = Base_Dir / "AI" / "models.json"

# 内置服务密钥清单；用户填写的密钥按 user_id 存数据库，不再写入 .env
API_KEY_FIELDS = [
    {"env_key": "GLM_API_KEY", "label": "智谱 GLM"},
    {"env_key": "SILICONFLOW_API_KEY", "label": "硅基流动 SiliconFlow"},
    {"env_key": "QIANFAN_AI_SEARCH_KEY", "label": "千帆联网搜索"},
    {"env_key": "ANY_SEARCH_KEY", "label": "AnySearch 联网搜索"},
    {"env_key": "AMAP_MAPS_API_KEY", "label": "高德地图 Web 服务"},
    {"env_key": "MINERU_API_KEY", "label": "MinerU 文档解析"},
]

_KNOWN_ABILITIES = [
    "chat", "tool_use", "reasoning", "code", "vision", "ocr", "cost",
    "translation", "text_to_image", "embedding", "asr",
    "offline", "general", "long_context", "math",
]
# cost 仅作价格标记：数值越高代表越贵，不参与模型候选排序。

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_ABILITY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _read_models_file() -> dict:
    return json.loads(MODELS_PATH.read_text(encoding="utf-8"))


def _configured_marker(env_key: str) -> bool:
    return bool(os.getenv(env_key))


def get_view() -> dict:
    """返回设置页所需的模型配置视图；不回传任何 API Key 明文。"""
    try:
        config = _read_models_file()
    except Exception as exc:
        return {"ok": False, "message": f"模型配置读取失败：{exc}"}

    models = config.get("models") or []
    for model in models:
        model.setdefault("enabled", True)
        model.setdefault("custom", False)
        model.setdefault("ability_weights", {}).setdefault("cost", 0)

    abilities = sorted(set(_KNOWN_ABILITIES) | {
        key for model in models for key in model.get("ability_weights", {})
    })

    api_keys = []
    seen_keys = set()
    for item in API_KEY_FIELDS:
        env_key = item["env_key"]
        seen_keys.add(env_key)
        api_keys.append({
            "env_key": env_key,
            "label": item["label"],
            "configured": _configured_marker(env_key),
            "custom": False,
        })
    for model in models:
        env_key = (model.get("api_key_env") or "").strip()
        if not model.get("custom") or not env_key or env_key in seen_keys:
            continue
        seen_keys.add(env_key)
        api_keys.append({
            "env_key": env_key,
            "label": f"自定义模型 · {model.get('model_id', env_key)}",
            "configured": _configured_marker(env_key),
            "custom": True,
        })

    return {"ok": True, "data": {
        "models": models,
        "api_keys": api_keys,
        "abilities": abilities,
        "quality_weight": 0.87,
        "speed_weight": 0.13,
    }}


def _validate_models(models) -> tuple[bool, object]:
    if not isinstance(models, list) or not models:
        return False, "模型列表不能为空"

    cleaned = []
    seen = set()
    for idx, raw in enumerate(models, 1):
        if not isinstance(raw, dict):
            return False, f"第 {idx} 个模型格式不正确"

        model_id = str(raw.get("model_id") or "").strip()
        if not _ID_RE.match(model_id):
            return False, f"第 {idx} 个模型的 model_id 不合法：{model_id}"
        if model_id in seen:
            return False, f"model_id 重复：{model_id}"
        seen.add(model_id)

        model_name = str(raw.get("model_name") or "").strip()
        if not model_name:
            return False, f"{model_id} 缺少 model_name"

        endpoint = str(raw.get("endpoint") or "").strip()
        parsed = urlparse(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False, f"{model_id} 的 endpoint 必须是合法的 http/https 地址"

        api_key_env = str(raw.get("api_key_env") or "").strip()
        if api_key_env and not _ENV_KEY_RE.match(api_key_env):
            return False, f"{model_id} 的 api_key_env 不合法：{api_key_env}"

        raw_weights = raw.get("ability_weights") or {}
        if not isinstance(raw_weights, dict):
            return False, f"{model_id} 的能力权重格式不正确"
        weights = {}
        for ability, value in raw_weights.items():
            if not _ABILITY_RE.match(str(ability)):
                return False, f"{model_id} 的能力名不合法：{ability}"
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False, f"{model_id} 的 {ability} 权重必须是数字"
            if value < 0 or value > 100:
                return False, f"{model_id} 的 {ability} 权重需在 0~100 之间"
            weights[str(ability)] = round(float(value), 2)
        weights.setdefault("cost", 0)

        raw_price = raw.get("price", 0)
        if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float)):
            return False, f"{model_id} 的 price 必须是数字"
        if raw_price < 0:
            return False, f"{model_id} 的 price 不能为负数"
        price = round(float(raw_price), 2)

        clean = {
            "model_id": model_id,
            "provider": str(raw.get("provider") or "custom").strip() or "custom",
            "endpoint": endpoint,
            "api_key_env": api_key_env,
            "model_name": model_name,
            "ability_weights": weights,
            "price": price,
            "enabled": bool(raw.get("enabled", True)),
            "custom": bool(raw.get("custom", False)),
        }

        for key in ("timeout", "stream_timeout"):
            value = raw.get(key)
            if value is not None:
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    return False, f"{model_id} 的 {key} 必须是数字"
                if number <= 0:
                    return False, f"{model_id} 的 {key} 必须大于 0"
                clean[key] = int(number) if number.is_integer() else number

        extra_body = raw.get("extra_body")
        if extra_body is not None:
            if not isinstance(extra_body, dict):
                return False, f"{model_id} 的 extra_body 必须是对象"
            clean["extra_body"] = extra_body

        cleaned.append(clean)

    return True, cleaned


def _validate_env_values(env_values) -> tuple[bool, object]:
    if env_values is None:
        return True, {}
    if not isinstance(env_values, dict):
        return False, "env_values 必须是对象"

    cleaned = {}
    for key, value in env_values.items():
        if not _ENV_KEY_RE.match(str(key)):
            return False, f"环境变量名不合法：{key}"
        text = "" if value is None else str(value).strip()
        if len(text) > 512:
            return False, f"{key} 的值过长（最多 512 字符）"
        cleaned[str(key)] = text
    return True, cleaned


