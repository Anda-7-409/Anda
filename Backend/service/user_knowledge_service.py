import json
import logging
from datetime import datetime

from sqlalchemy.orm import Session

from Backend.models.model_config import UserModelConfig
from Backend.models.user_knowledge import UserKnowledgeEntry
from AI import model_router

log = logging.getLogger("anda.user_knowledge")

MAX_TITLE = 128
MAX_CONTENT = 5000


def _cos(a, b) -> float:
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    dot = sum(float(a[i]) * float(b[i]) for i in range(n))
    na = sum(float(x) * float(x) for x in a[:n]) ** 0.5
    nb = sum(float(x) * float(x) for x in b[:n]) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _entry_text(title: str, content: str) -> str:
    return f"标题：{title}\n内容：{content}"


def _ensure_config_row(db: Session, user_id: int) -> UserModelConfig:
    row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
    if not row:
        row = UserModelConfig(user_id=user_id)
        db.add(row)
    return row


def get_system_enabled(db: Session, user_id: int) -> bool:
    row = db.query(UserModelConfig).filter(UserModelConfig.user_id == user_id).first()
    return True if row is None or row.system_kb_enabled is None else bool(row.system_kb_enabled)


def set_system_enabled(db: Session, user_id: int, enabled: bool) -> dict:
    try:
        row = _ensure_config_row(db, user_id)
        row.system_kb_enabled = bool(enabled)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("系统知识库开关保存失败 user_id=%s", user_id)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": "安工大知识库已" + ("启用" if enabled else "禁用")}


def list_entries(db: Session, user_id: int) -> list:
    rows = (db.query(UserKnowledgeEntry)
            .filter(UserKnowledgeEntry.user_id == user_id)
            .order_by(UserKnowledgeEntry.updated_at.desc())
            .all())
    return [{
        "id": r.id,
        "title": r.title,
        "content": r.content,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    } for r in rows]


def add_entry(db: Session, user_id: int, title: str, content: str) -> dict:
    title = (title or "").strip()
    content = (content or "").strip()
    if not title:
        return {"ok": False, "message": "标题不能为空"}
    if not content:
        return {"ok": False, "message": "内容不能为空"}
    if len(title) > MAX_TITLE:
        return {"ok": False, "message": f"标题最多 {MAX_TITLE} 字"}
    if len(content) > MAX_CONTENT:
        return {"ok": False, "message": f"内容最多 {MAX_CONTENT} 字"}

    try:
        vector = model_router.embed([_entry_text(title, content)])[0]
    except Exception as exc:
        log.warning("个人知识条目向量化失败 user_id=%s：%s", user_id, exc)
        return {"ok": False, "message": "向量化模型不可用，条目暂时无法保存"}

    try:
        entry = UserKnowledgeEntry(
            user_id=user_id,
            title=title,
            content=content,
            embedding=json.dumps(vector),
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
    except Exception as exc:
        db.rollback()
        log.exception("个人知识条目保存失败 user_id=%s", user_id)
        return {"ok": False, "message": f"保存失败：{exc}"}
    return {"ok": True, "message": "已加入个人知识库", "data": {"id": entry.id}}


def delete_entry(db: Session, user_id: int, entry_id: int) -> dict:
    entry = (db.query(UserKnowledgeEntry)
             .filter(UserKnowledgeEntry.id == entry_id,
                     UserKnowledgeEntry.user_id == user_id)
             .first())
    if not entry:
        return {"ok": False, "message": "条目不存在或不属于当前账号"}
    try:
        db.delete(entry)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("个人知识条目删除失败 user_id=%s entry_id=%s", user_id, entry_id)
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": "已删除"}


def search(db: Session, user_id: int, query: str, top_k: int = 3) -> list:
    rows = db.query(UserKnowledgeEntry).filter(UserKnowledgeEntry.user_id == user_id).all()
    if not rows:
        return []
    try:
        qvec = model_router.embed([query])[0]
    except Exception as exc:
        log.warning("个人知识库检索向量化失败 user_id=%s：%s", user_id, exc)
        return []
    hits = []
    for row in rows:
        try:
            vec = json.loads(row.embedding or "[]")
        except Exception:
            continue
        score = _cos(qvec, vec)
        hits.append({
            "score": score,
            "no": f"个人条目{row.id}",
            "content": _entry_text(row.title, row.content),
            "source": "personal",
        })
    hits.sort(key=lambda h: -h["score"])
    return hits[:top_k]


def get_view(db: Session, user_id: int) -> dict:
    from tool import knowledge
    return {
        "ok": True,
        "data": {
            "system_enabled": get_system_enabled(db, user_id),
            "system_status": knowledge.status(),
            "entries": list_entries(db, user_id),
        },
    }
