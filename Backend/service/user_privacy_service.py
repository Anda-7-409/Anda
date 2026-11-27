from datetime import datetime

from sqlalchemy.orm import Session

from Backend.models.user_privacy import UserPrivacy

_FIELDS = {
    "stats": "allow_stats",
    "search": "allow_search_feedback",
    "degrade": "allow_degrade_report",
    "guidance": "guidance_mode",
}
# consent_at 只记录数据授权类选择，引导模式不参与“是否已询问数据授权”的判断
_CONSENT_FIELDS = ("allow_stats", "allow_search_feedback", "allow_degrade_report")


def get_config(db: Session, user_id: int) -> dict:
    """读取用户授权；没有记录时视为全 False，且不自动建行（未询问过的状态要保持可识别）。"""
    row = db.query(UserPrivacy).filter(UserPrivacy.user_id == user_id).first()
    if not row:
        return {
            "allow_stats": False,
            "allow_search_feedback": False,
            "allow_degrade_report": False,
            "guidance_mode": True,
            "consent_at": None,
            "configured": False,
        }
    return {
        "allow_stats": bool(row.allow_stats),
        "allow_search_feedback": bool(row.allow_search_feedback),
        "allow_degrade_report": bool(row.allow_degrade_report),
        "guidance_mode": True if row.guidance_mode is None else bool(row.guidance_mode),
        "consent_at": row.consent_at.isoformat() if row.consent_at else None,
        "configured": row.consent_at is not None,
    }


def set_flags(db: Session, user_id: int, stats=None, search=None, degrade=None,
              guidance=None, mark_decided: bool = False) -> dict:
    """逐项更新：传入 None 的项保持不变；数据类授权开启时补写 consent_at。"""
    row = db.query(UserPrivacy).filter(UserPrivacy.user_id == user_id).first()
    if not row:
        row = UserPrivacy(user_id=user_id, allow_stats=False,
                          allow_search_feedback=False, allow_degrade_report=False,
                          guidance_mode=True)
        db.add(row)
    for key, value in (("stats", stats), ("search", search),
                       ("degrade", degrade), ("guidance", guidance)):
        if value is not None:
            setattr(row, _FIELDS[key], bool(value))
    if mark_decided or any(getattr(row, col) for col in _CONSENT_FIELDS):
        if row.consent_at is None:
            row.consent_at = datetime.utcnow()
    try:
        db.commit()
    except Exception:
        db.rollback()
        return {"ok": False, "message": "隐私设置保存失败，请稍后重试"}
    return {"ok": True, "message": "隐私设置已保存", "data": get_config(db, user_id)}
