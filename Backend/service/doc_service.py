import json
from datetime import datetime
from pathlib import Path

from Backend.config import Base_Dir

DOC_DIR = Base_Dir / "doc"
INDEX_PATH = DOC_DIR / "docs_index.json"


def _load_index() -> list:
    if not INDEX_PATH.is_file():
        return []
    data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    return data.get("documents") or []


def _doc_path(item: dict) -> Path | None:
    name = str(item.get("file") or "")
    if not name:
        return None
    path = (DOC_DIR / name).resolve()
    if DOC_DIR.resolve() not in path.parents:
        return None
    return path


def _meta(item: dict, path: Path) -> dict:
    stat = path.stat()
    return {
        "slug": item.get("slug"),
        "title": item.get("title") or item.get("slug"),
        "category": item.get("category") or "其他",
        "description": item.get("description") or "",
        "icon": item.get("icon") or "📄",
        "version": item.get("version") or "",
        "public": bool(item.get("public", False)),
        "updated_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
    }


def list_docs(authenticated: bool) -> dict:
    out = []
    for item in _load_index():
        if not item.get("public", False) and not authenticated:
            continue
        path = _doc_path(item)
        if not path or not path.is_file():
            continue
        out.append(_meta(item, path))
    return {"ok": True, "data": {"documents": out}}


def get_doc_meta(slug: str) -> dict | None:
    for item in _load_index():
        if item.get("slug") != slug:
            continue
        path = _doc_path(item)
        if not path or not path.is_file():
            return None
        return _meta(item, path)
    return None


def get_doc(slug: str, authenticated: bool) -> dict:
    for item in _load_index():
        if item.get("slug") != slug:
            continue
        if not item.get("public", False) and not authenticated:
            return {"ok": False, "status": 401, "message": "该文档需要登录后查看"}
        path = _doc_path(item)
        if not path or not path.is_file():
            return {"ok": False, "status": 404, "message": "文档暂时不可用"}
        data = _meta(item, path)
        data["content"] = path.read_text(encoding="utf-8")
        return {"ok": True, "data": data}
    return {"ok": False, "status": 404, "message": "没有找到这份文档"}
