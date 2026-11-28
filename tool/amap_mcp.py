# amap_mcp.py — 高德地图 REST 客户端（"Web服务"类型 Key）——安答的活地图 (๑•̀ㅂ•́)و✧
# 契约（消费方：Backend/service/nav_service.py）：
#   geocode(address, city)    -> {"ok","location":"lng,lat","name"} | {"ok":False,"error"}
#   search_poi(keyword, city) -> {"ok","pois":[{"name","address","location"}]} | {"ok":False,"error"}
#   route(origin, dest, mode, city) -> {"ok","distance":米,"duration":秒,"steps":[{"instruction"}]} | {"ok":False,"error"}
# mode: walk / drive / bus / riding（ride 会归一到 riding）
import logging
import re

import requests

from Backend import config

log = logging.getLogger("anda.amap")
_BASE = "https://restapi.amap.com"


def _clean(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html or "").strip()


def _check(payload, v4: bool = False) -> str:
    """高德业务错误码：HTTP 200 也可能是 Key 失效/配额耗尽，不能只看 raise_for_status。"""
    if not isinstance(payload, dict):
        return "地图服务返回格式异常"
    if v4:
        code = payload.get("errcode")
        if code not in (None, 0, "0"):
            return f"高德路线服务异常：{payload.get('info') or payload.get('errmsg') or code}"
        return ""
    if str(payload.get("status") or "") not in ("1", ""):
        return f"高德服务异常：{payload.get('info') or 'Key 无效或配额不足'}"
    infocode = str(payload.get("infocode") or "")
    if infocode and infocode != "10000":
        return f"高德服务异常：{payload.get('info') or infocode}"
    return ""


def geocode(addr: str, city: str = "") -> dict:
    if not config.AMAP_MAPS_API_KEY:
        return {"ok": False, "error": "未配置高德 Key（AMAP_MAPS_API_KEY）"}
    try:
        r = requests.get(f"{_BASE}/v3/geocode/geo",
                         params={"key": config.AMAP_MAPS_API_KEY, "address": addr, "city": city},
                         timeout=10)
        r.raise_for_status()
        data = r.json()
        err = _check(data)
        if err:
            return {"ok": False, "error": err}
        geo = (data.get("geocodes") or [None])[0]
        if not geo or not geo.get("location"):
            return {"ok": False, "error": f"没有找到「{addr}」的位置"}
        return {"ok": True, "location": geo["location"], "name": geo.get("formatted_address") or addr}
    except Exception as e:
        log.warning("高德地理编码服务挂了 (＞﹏＜)： %s", e)
        return {"ok": False, "error": "地理编码服务异常，请稍后再试"}


def search_poi(q: str, city: str = "") -> dict:
    if not config.AMAP_MAPS_API_KEY:
        return {"ok": False, "error": "未配置高德 Key（AMAP_MAPS_API_KEY）"}
    try:
        r = requests.get(f"{_BASE}/v3/place/text",
                         params={"key": config.AMAP_MAPS_API_KEY, "keywords": q,
                                 "city": city, "offset": 5, "page": 1},
                         timeout=10)
        r.raise_for_status()
        data = r.json()
        err = _check(data)
        if err:
            return {"ok": False, "error": err}
        pois = data.get("pois") or []
        if not pois:
            return {"ok": False, "error": f"没有找到「{q}」相关地点"}
        return {"ok": True, "pois": [{"name": p.get("name", ""), "address": p.get("address") or "",
                                      "location": p.get("location", "")} for p in pois]}
    except Exception as e:
        log.warning("高德地点搜索服务挂了 (＞﹏＜)： %s", e)
        return {"ok": False, "error": "地点搜索服务异常，请稍后再试"}


def _route_steps(steps: list, *fields: str) -> list:
    # 依次尝试多个字段名：不同接口/版本字段不同（新版 instruction，旧版 html）——空步骤直接丢掉，别给用户空 li
    out = []
    for s in steps or []:
        text = ""
        for f in fields:
            if s.get(f):
                text = _clean(s[f])
                break
        if text:
            out.append({"instruction": text})
    return out


def route(origin: str, dest: str, mode: str = "walk", city: str = "") -> dict:
    if not config.AMAP_MAPS_API_KEY:
        return {"ok": False, "error": "未配置高德 Key（AMAP_MAPS_API_KEY）"}
    mode = {"ride": "riding", "car": "drive"}.get(str(mode or "").lower(), str(mode or "").lower())
    try:
        if mode == "drive":
            r = requests.get(f"{_BASE}/v3/direction/driving",
                             params={"key": config.AMAP_MAPS_API_KEY, "origin": origin,
                                     "destination": dest}, timeout=10)
            r.raise_for_status()
            data = r.json()
            err = _check(data)
            if err:
                return {"ok": False, "error": err}
            path = ((data.get("route") or {}).get("paths") or [None])[0]
            if not path:
                return {"ok": False, "error": "没有规划到驾车路线"}
            return {"ok": True, "distance": path.get("distance"), "duration": path.get("duration"),
                    "steps": _route_steps(path.get("steps") or [], "instruction")}

        if mode == "bus":
            r = requests.get(f"{_BASE}/v3/direction/transit/integrated",
                             params={"key": config.AMAP_MAPS_API_KEY, "origin": origin,
                                     "destination": dest, "city": city, "strategy": 0}, timeout=10)
            r.raise_for_status()
            data = r.json()
            err = _check(data)
            if err:
                return {"ok": False, "error": err}
            transits = (data.get("route") or {}).get("transits") or []
            transit = next((t for t in transits if t), None)
            if not transit:
                return {"ok": False, "error": "没有规划到公交路线"}
            steps = []
            for seg in transit.get("segments") or []:
                for s in (seg.get("walking") or {}).get("steps") or []:
                    text = _clean(s.get("html", "") or s.get("instruction", ""))
                    if text:
                        steps.append({"instruction": text})
                for line in (seg.get("bus") or {}).get("buslines") or []:
                    name = str(line.get("name") or "").strip()
                    if name:
                        steps.append({"instruction": f"乘坐 {name}"})
            # distance 是全程距离；walking_distance 只算步行，不能当全程用
            distance = transit.get("distance") or transit.get("walking_distance")
            return {"ok": True, "distance": distance, "duration": transit.get("duration"),
                    "steps": steps}

        if mode == "riding":
            # 优先 v4 电动车接口：{"errcode":0,"data":{"paths":[...]}}，业务码在顶层。
            # 该接口需要单独权限，Key 未开通会返回 INSUFFICIENT_PRIVILEGES，
            # 此时静默降级到 v3 骑行接口，避免把“骑行”变成报错或步行路线。
            try:
                r = requests.get(f"{_BASE}/v4/direction/electrobike",
                                 params={"key": config.AMAP_MAPS_API_KEY, "origin": origin,
                                         "destination": dest}, timeout=10)
                r.raise_for_status()
                data = r.json()
                err = _check(data, v4=True)
                if not err:
                    path = ((data.get("data") or {}).get("paths") or [None])[0]
                    if path:
                        return {"ok": True, "distance": path.get("distance"),
                                "duration": path.get("duration"),
                                "steps": _route_steps(path.get("steps") or [], "instruction")}
                else:
                    log.info("高德 v4 骑行不可用（%s），降级 v3 骑行接口", err)
            except Exception as e:
                log.warning("高德 v4 骑行异常（%s），降级 v3 骑行接口", e)

            r = requests.get(f"{_BASE}/v3/direction/riding",
                             params={"key": config.AMAP_MAPS_API_KEY, "origin": origin,
                                     "destination": dest}, timeout=10)
            r.raise_for_status()
            data = r.json()
            err = _check(data)
            if err:
                return {"ok": False, "error": err}
            path = ((data.get("route") or {}).get("paths") or [None])[0]
            if not path:
                return {"ok": False, "error": "没有规划到骑行路线"}
            return {"ok": True, "distance": path.get("distance"), "duration": path.get("duration"),
                    "steps": _route_steps(path.get("steps") or [], "instruction", "html")}

        # 默认步行
        r = requests.get(f"{_BASE}/v3/direction/walking",
                         params={"key": config.AMAP_MAPS_API_KEY, "origin": origin,
                                 "destination": dest}, timeout=10)
        r.raise_for_status()
        data = r.json()
        err = _check(data)
        if err:
            return {"ok": False, "error": err}
        path = ((data.get("route") or {}).get("paths") or [None])[0]
        if not path:
            return {"ok": False, "error": "没有规划到步行路线"}
        return {"ok": True, "distance": path.get("distance"), "duration": path.get("duration"),
                "steps": _route_steps(path.get("steps") or [], "instruction", "html")}
    except Exception as e:
        log.warning("高德路线规划服务挂了 (＞﹏＜)： %s", e)
        return {"ok": False, "error": "路线规划服务异常，请稍后再试"}
