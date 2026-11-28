import os
from pathlib import Path

Base_Dir = Path(__file__).parent.parent
Data_Dir = Base_Dir / "Data"
APP_DB_PATH = Data_Dir / "app.db"
Knowledge_DB_PATH = Data_Dir / "Knowledge.db"
UPLOAD_DIR = Data_Dir / "uploads"

def _load_env() -> None:
    env_path = Base_Dir / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())

_load_env()

QQ_EMAIL_USER = os.environ.get("QQ_EMAIL_USER","")
QQ_EMAIL_AUTH_CODE = os.environ.get("QQ_EMAIL_AUTH_CODE","")

# 默认管理员：首次启动自动建号（已激活，跳过邮箱验证）；可用环境变量覆盖，部署后建议改密码
DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Anda@admin")
DEFAULT_ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@anda.local")

# 管理员鉴权：以 user.is_admin 为准；ADMIN_USER_ID 仅作显式覆盖（兼容旧部署）
def _env_admin_id():
    raw = os.environ.get("ADMIN_USER_ID")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None

ADMIN_USER_ID = _env_admin_id()

FRONTEND_BASE_URL = os.environ.get("FRONTEND_BASE_URL","https://anda.dpdns.org")

TOKEN_TTL_SECONDS = 15 * 60
SESSION_TTL_SECONDS = 24 * 60 * 60

# 模型清单（endpoint/model_name/ability_weights 等）统一由 AI/models.json 管理，
# 此处只保留搜索、文档解析、地图等直接消费的环境变量配置（各管各的，井水不犯河水 (๑•̀ㅂ•́)و✧）。

QIANFAN_AI_SEARCH_KEY = os.environ.get("QIANFAN_AI_SEARCH_KEY", "")
ANY_SEARCH_KEY = os.environ.get("ANY_SEARCH_KEY") or os.environ.get("ANYSEARCH_API_KEY", "")
SEARCH_COOLDOWN_SECONDS = int(os.environ.get("SEARCH_COOLDOWN_SECONDS", "60"))

MINERU_API_KEY = os.environ.get("MINERU_API_KEY", "")
MINERU_MODEL = os.environ.get("MINERU_MODEL", "vlm")  
DOC_PARSE_MAX_WAIT_SECONDS = int(os.environ.get("DOC_PARSE_MAX_WAIT_SECONDS", "100"))

# —— 高德地图 REST（tool/amap_mcp.py：地理编码 + 路径规划，需"Web服务"类型 Key）——
AMAP_MAPS_API_KEY = os.environ.get("AMAP_MAPS_API_KEY", "")
NAV_DEFAULT_PLACE = os.environ.get("NAV_DEFAULT_PLACE", "安徽工业大学")
NAV_DEFAULT_CITY = os.environ.get("NAV_DEFAULT_CITY", "马鞍山")
