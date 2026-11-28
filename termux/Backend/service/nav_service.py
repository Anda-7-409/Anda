"""定位与导航服务。

坐标基统一：浏览器上报的 WGS84 在入库前转换为 GCJ-02；高德 geocode/POI/路线全部使用 GCJ-02。
定位缓存落在 app.db（而非模块级字典），避免 uvicorn 多 worker 时上下报、规划落在不同进程。
"""
import math
import re
import sqlite3
import time
from typing import Optional
from urllib.parse import quote

from Backend import config
from tool import amap_mcp

LOC_TTL_SECONDS = 10 * 60
DEFAULT_ORIGIN_TTL_SECONDS = 24 * 60 * 60
MAX_ACCURACY_METERS = 1000
CITY = config.NAV_DEFAULT_CITY
DEFAULT_PLACE = config.NAV_DEFAULT_PLACE

_COORD = re.compile(r"^\d{1,3}\.\d+,\d{1,3}\.\d+$")
_MODE_ALIASES = {
    "walk": "walk", "步行": "walk",
    "ride": "riding", "riding": "riding", "bike": "riding",
    "骑行": "riding", "骑车": "riding", "自行车": "riding", "骑电动车": "riding",
    "drive": "drive", "car": "drive", "驾车": "drive", "开车": "drive", "自驾": "drive",
    "bus": "bus", "公交": "bus", "地铁": "bus", "乘车": "bus",
}
_URI_MODES = {"walk": "walk", "riding": "ride", "drive": "car", "bus": "bus"}

_PI = math.pi
_A = 6378245.0
_EE = 0.00669342162296594323


def _conn() -> sqlite3.Connection:
    config.APP_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(config.APP_DB_PATH), timeout=5)
    conn.execute("""CREATE TABLE IF NOT EXISTS nav_location(
        user_id INTEGER PRIMARY KEY,
        lng REAL, lat REAL, accuracy REAL DEFAULT 0,
        updated_at REAL, name TEXT DEFAULT '')""")
    return conn


def _split_coord(value: str):
    try:
        lng_s, lat_s = str(value or "").split(",", 1)
        lng, lat = float(lng_s), float(lat_s)
        if math.isfinite(lng) and math.isfinite(lat):
            return lng, lat
    except (TypeError, ValueError):
        pass
    return None, None


def _out_of_china(lng: float, lat: float) -> bool:
    return not (73.66 < lng < 135.05 and 3.86 < lat < 53.55)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * _PI) + 20.0 * math.sin(2.0 * x * _PI)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * _PI) + 40.0 * math.sin(y / 3.0 * _PI)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * _PI) + 320.0 * math.sin(y * _PI / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lng(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * _PI) + 20.0 * math.sin(2.0 * x * _PI)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * _PI) + 40.0 * math.sin(x / 3.0 * _PI)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * _PI) + 300.0 * math.sin(x / 30.0 * _PI)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lng: float, lat: float) -> tuple:
    """WGS84（浏览器定位）→ GCJ-02（高德），境外坐标原样返回。"""
    if _out_of_china(lng, lat):
        return lng, lat
    dlat = _transform_lat(lng - 105.0, lat - 35.0)
    dlng = _transform_lng(lng - 105.0, lat - 35.0)
    radlat = lat / 180.0 * _PI
    magic = math.sin(radlat)
    magic = 1 - _EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_A * (1 - _EE)) / (magic * sqrtmagic) * _PI)
    dlng = (dlng * 180.0) / (_A / sqrtmagic * math.cos(radlat) * _PI)
    return lng + dlng, lat + dlat


def _to_gcj02(lng: float, lat: float, coord_type: str) -> tuple:
    if str(coord_type or "wgs84").lower() in ("wgs84", "wgs", "gps"):
        return wgs84_to_gcj02(lng, lat)
    return lng, lat


def _normalize_mode(mode: str) -> str:
    return _MODE_ALIASES.get(str(mode or "").strip().lower(), "walk")


def _num(value, default: float = 0.0) -> float:
    try:
        n = float(value)
        return n if math.isfinite(n) else default
    except (TypeError, ValueError):
        return default


def _save_origin(key: int, lng: float, lat: float, name: str, accuracy: float = 0.0) -> None:
    with _conn() as conn:
        conn.execute("""INSERT INTO nav_location(user_id, lng, lat, accuracy, updated_at, name)
            VALUES(?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET lng=excluded.lng, lat=excluded.lat,
                accuracy=excluded.accuracy, updated_at=excluded.updated_at, name=excluded.name""",
            (key, lng, lat, accuracy, time.time(), name or ""))


def _get_row(key: int):
    with _conn() as conn:
        row = conn.execute(
            "SELECT lng, lat, accuracy, updated_at, name FROM nav_location WHERE user_id=?",
            (key,)).fetchone()
    return row


def update_location(user_id: int, lng: float, lat: float,
                    accuracy: float = 0.0, coord_type: str = "wgs84") -> None:
    try:
        lng, lat = float(lng), float(lat)
    except (TypeError, ValueError):
        return
    if not (math.isfinite(lng) and math.isfinite(lat)):
        return
    if _num(accuracy) > MAX_ACCURACY_METERS:
        return
    glng, glat = _to_gcj02(lng, lat, coord_type)
    _save_origin(int(user_id), glng, glat, "我的实时位置", _num(accuracy))


def get_location(user_id: int) -> Optional[str]:
    row = _get_row(int(user_id))
    if not row or row[0] is None or row[1] is None:
        return None
    if time.time() - float(row[3] or 0) >= LOC_TTL_SECONDS:
        with _conn() as conn:
            conn.execute("DELETE FROM nav_location WHERE user_id=?", (int(user_id),))
        return None
    return f"{row[0]},{row[1]}"


def default_origin() -> str:
    row = _get_row(0)
    if row and row[0] is not None and time.time() - float(row[3] or 0) < DEFAULT_ORIGIN_TTL_SECONDS:
        return f"{row[0]},{row[1]}"
    geo = amap_mcp.geocode(DEFAULT_PLACE, city=CITY)
    if not geo["ok"]:
        return ""
    lng, lat = _split_coord(geo["location"])
    if lng is None:
        return ""
    _save_origin(0, lng, lat, geo.get("name") or DEFAULT_PLACE)
    return geo["location"]


def _poi_score(poi: dict, keyword: str) -> float:
    name = str(poi.get("name") or "")
    address = str(poi.get("address") or "")
    score = 0.0
    if name == keyword:
        score += 100
    elif keyword and keyword in name:
        score += 60
    elif keyword and keyword in address:
        score += 30
    if poi.get("location"):
        score += 10
    # 只有用户问题本身提到学校/校区时，校园 POI 才加分；避免搜"合肥南站"却被安工大 POI 截胡
    if any(k in keyword for k in ("安工大", "安徽工业大学", "佳山", "秀山")) \
            and "安徽工业大学" in name + address:
        score += 40
    return score


_LOCAL_HINTS = ("安工大", "安徽工业大学", "佳山", "秀山", CITY)
_REMOTE_CITY_HINTS = (
    "北京", "上海", "广州", "深圳", "合肥", "南京", "杭州", "武汉", "成都", "重庆",
    "西安", "苏州", "无锡", "芜湖", "铜陵", "蚌埠", "黄山", "滁州",
)


def _city_order(target: str) -> tuple:
    """本地 POI（逸夫楼/食堂/佳山校区）先查马鞍山；带外地城市名的先查全国，避免被本地同名截胡。"""
    if any(k in target for k in _LOCAL_HINTS):
        return CITY, ""
    if any(k in target for k in _REMOTE_CITY_HINTS) or len(target) >= 8:
        return "", CITY
    return CITY, ""


def resolve_dest(target: str) -> tuple:
    target = (target or "").strip()
    if _COORD.match(target):
        return target, "目标地点"
    cities = _city_order(target)
    for city in cities:
        got = amap_mcp.search_poi(target, city=city)
        if not got["ok"]:
            continue
        with_location = [p for p in got.get("pois", []) if p.get("location")]
        if with_location:
            pick = max(with_location, key=lambda p: _poi_score(p, target))
            return pick["location"], pick.get("name") or target
    for city in cities:
        geo = amap_mcp.geocode(target, city=city)
        if geo["ok"]:
            return geo["location"], geo.get("name") or target
    return "", f"没有找到「{target}」相关地点，换个说法试试哦 (´･ω･`)"


def plan(user_id: int, target: str, mode: str = "walk", origin: str = "",
         city: str = "", coord_type: str = "gcj02") -> dict:
    target = (target or "").strip()
    if not target:
        return {"ok": False, "message": "缺少目的地哦 (´･ω･`) 要去哪儿呀？"}
    mode = _normalize_mode(mode)

    used_default = False
    if origin:
        if _COORD.match(origin):
            glng, glat = _split_coord(origin)
            if glng is None:
                return {"ok": False, "message": "起点坐标格式不对，应该是「经度,纬度」哦 (＞﹏＜)"}
            clng, clat = _to_gcj02(glng, glat, coord_type)
            origin_coord, origin_name = f"{clng},{clat}", "指定起点"
        else:
            origin_coord, origin_name = resolve_dest(origin)
            if not origin_coord:
                return {"ok": False, "message": f"没找到起点「{origin}」，换个说法试试"}
    else:
        reported = get_location(user_id)
        if reported:
            origin_coord, origin_name = reported, "我的实时位置"
        else:
            origin_coord, origin_name = default_origin(), DEFAULT_PLACE
            used_default = True
        if not origin_coord:
            return {"ok": False,
                    "message": "还不知道你的当前位置呢 (´•̥ω•̥`) 请点击聊天框旁的 📍 定位按钮并允许浏览器定位授权"}

    if _COORD.match(target):
        dest, dest_name = target, "目标地点"
    else:
        dest, dest_name = resolve_dest(target)
        if not dest:
            return {"ok": False, "message": dest_name}

    got = amap_mcp.route(origin_coord, dest, mode, city=city or CITY)
    if not got["ok"]:
        return {"ok": False, "message": got["error"]}

    distance_m = round(_num(got.get("distance")), 1)
    duration_min = max(1, round(_num(got.get("duration")) / 60))
    uri_mode = _URI_MODES.get(mode, "walk")
    uri = (f"https://uri.amap.com/navigation?from={origin_coord}"
           f"&fromName={quote(origin_name)}&to={dest}&toName={quote(dest_name)}"
           f"&mode={uri_mode}&policy=1&src=anda&coordinate=gaode&callnative=0")
    return {"ok": True, "data": {
        "target": target, "origin": origin_coord, "origin_name": origin_name,
        "destination": dest_name, "mode": mode, "used_default_origin": used_default,
        "distance_m": distance_m, "distance_km": round(distance_m / 1000, 2),
        "duration_min": duration_min,
        "steps": [s for s in (got.get("steps") or []) if s.get("instruction")], "uri": uri,
    }}


_NAV_WORDS = ("怎么过去", "怎么去", "怎么走", "如何去", "带我去", "帮我导航", "导航到", "导航去",
              "规划路线", "规划一下", "路线", "过去怎么", "咋去", "咋走", "导航",
              "有多远", "多少公里", "多远", "几公里")
_EXTRA_FILLERS = ("帮我", "请问", "请", "一下")
_MODE_WORDS = ("骑电动车", "自行车", "骑车", "骑行", "公交", "地铁", "开车", "驾车", "步行", "自驾")
_TAIL_WORDS = ("怎么走", "怎么去", "怎么过去", "如何去", "咋走", "咋去", "多远", "几公里", "路线", "导航")


def _extract_nav_parts(utterance: str) -> tuple:
    """从自然语言中拆出 (目的地, 显式起点)；只删导航词和句尾疑问词，不破坏地名里的「的/到」。"""
    s = (utterance or "").strip()
    for w in sorted(set(_NAV_WORDS + _EXTRA_FILLERS + _MODE_WORDS), key=len, reverse=True):
        s = s.replace(w, "")
    s = re.sub(r"[？?！!。.，,~～\s]+", "", s)
    m = re.match(r"^从(.+?)到(.+)$", s)
    if m:
        return m.group(2), m.group(1)
    m = re.match(r"^这里离(.+)$", s) or re.match(r"^离(.+)$", s)
    if m:
        return m.group(1), ""
    for w in ("前往", "到", "去", "至"):
        if w in s:
            s = s.split(w, 1)[1]
            break
    for w in _TAIL_WORDS:
        if s.endswith(w):
            s = s[:-len(w)]
            break
    return s, ""


def _detect_mode(utterance: str) -> str:
    u = utterance or ""
    for keys, mode in (
            (("骑行", "骑车", "自行车", "骑电动车"), "riding"),
            (("公交", "地铁", "乘车"), "bus"),
            (("驾车", "开车", "自驾"), "drive")):
        if any(k in u for k in keys):
            return mode
    return "walk"


def nav_tool(utterance: str, user_id: int, **_) -> dict:
    target, explicit_origin = _extract_nav_parts(utterance)
    if not target:
        return {"ok": False, "error": "没听出目的地呢 (´･ω･`) 试试说：导航到逸夫楼"}
    got = plan(user_id, target, mode=_detect_mode(utterance), origin=explicit_origin)
    if not got["ok"]:
        return {"ok": False, "error": got["message"]}
    data = got["data"]
    steps = [s.get("instruction", "") for s in data["steps"][:6] if s.get("instruction")]
    return {"ok": True, "起点": "学校默认位置：" + data["origin_name"] if data["used_default_origin"]
            else data["origin_name"],
            "目的地": data["destination"], "方式": data["mode"],
            "距离_公里": data["distance_km"], "距离_米": data["distance_m"],
            "预计_分钟": data["duration_min"], "高德导航链接": data["uri"],
            "路线要点": steps}
