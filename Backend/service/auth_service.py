import hashlib
import logging
import secrets
import shutil
import threading
import time
from pathlib import Path

from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from Backend.config import (ADMIN_USER_ID, DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD,
                            DEFAULT_ADMIN_USERNAME, FRONTEND_BASE_URL, SESSION_TTL_SECONDS,
                            TOKEN_TTL_SECONDS, UPLOAD_DIR)
from Backend.database import get_db
from Backend.models.chat import ChatMessage
from Backend.models.memo import Memo
from Backend.models.reminder import Reminder
from Backend.models.schedule import Course
from Backend.models.user import User
from Backend.service import doc_service, email_service

log = logging.getLogger("anda.auth")


# ---------- 密码哈希：PBKDF2 + 随机盐，防的是拖库；在线爆破靠下面的限流 ----------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return f"{salt}:{dk.hex()}"

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        salt, digest = hashed_password.split(":", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode(), salt.encode(), 120_000)
    return secrets.compare_digest(dk.hex(), digest)


# ---------- 登录态 token 只存 SHA-256 摘要：拖库也无法直接冒用会话（安全小金库 (๑•̀ㅂ•́)و✧） ----------
def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- 内存限流：滑动窗口计数，防在线爆破 / 批量注册 / 邮件轰炸（总有人想搞事情 (。•́︿•̀。)） ----------
_rl_lock = threading.Lock()
_rl_hits = defaultdict(deque)   # key -> 窗口内被放行请求的 monotonic 时间戳

def _rate_limit(key: str, max_calls: int, window_seconds: int) -> bool:
    """放行返回 True；窗口内已达上限返回 False。进程重启即清零，学生项目够用（重启也算一种"重置"嘛 (¬‿¬)）。"""
    now = time.monotonic()
    with _rl_lock:
        dq = _rl_hits[key]
        while dq and now - dq[0] > window_seconds:
            dq.popleft()
        if len(dq) >= max_calls:
            return False
        dq.append(now)
        return True

_LOGIN_LIMIT = (10, 5 * 60)       # 同一 IP+用户名：10 次 / 5 分钟（定向爆破）
_LOGIN_IP_LIMIT = (30, 5 * 60)    # 同一 IP：30 次 / 5 分钟（换用户名扫号）
_REGISTER_LIMIT = (10, 3600)      # 同一 IP 注册（触发发信）：10 次 / 小时
_FORGOT_LIMIT = (10, 3600)        # 同一 IP 忘记密码：10 次 / 小时
_FORGOT_EMAIL_LIMIT = (5, 3600)   # 同一邮箱收重置邮件：5 封 / 小时（防邮件轰炸，真被刷过才懂有多烦 (。•́︿•̀。)）
_DELETE_LIMIT = (5, 5 * 60)       # 同一账号注销密码校验：5 次 / 5 分钟（不可逆操作，手抖也不能连点 (＞﹏＜)）

_UNIFIED_FORGOT_MSG = "若该邮箱已注册，重置链接将发送至邮箱，请注意查收（15分钟内有效）"


def _expires(ttl: int) -> datetime:
    return datetime.utcnow() + timedelta(seconds=ttl)


def is_admin(user) -> bool:
    """统一管理员判定：is_admin 标记为准，ADMIN_USER_ID 仅作显式覆盖。"""
    if not user:
        return False
    return bool(getattr(user, "is_admin", False)) or (ADMIN_USER_ID is not None and user.id == ADMIN_USER_ID)


def ensure_default_admin(db: Session) -> dict:
    """首次启动建默认管理员（已激活、直接可登录）；同名账号已存在则只补管理员标记，不覆盖密码。"""
    admin = db.query(User).filter(User.username == DEFAULT_ADMIN_USERNAME).first()
    if admin:
        if not admin.is_admin or not admin.is_active:
            admin.is_admin = True
            admin.is_active = True
            db.commit()
            log.info("默认管理员账号已存在 -> 补齐管理员标记与激活状态 user_id=%s", admin.id)
        return {"ok": True, "created": False, "user_id": admin.id}

    email = DEFAULT_ADMIN_EMAIL
    if db.query(User).filter(User.email == email).first():
        email = f"admin+{secrets.token_hex(4)}@anda.local"   # 邮箱被占用时换一个，不让初始化失败
    try:
        admin = User(username=DEFAULT_ADMIN_USERNAME, email=email,
                     password_hash=hash_password(DEFAULT_ADMIN_PASSWORD),
                     is_active=True, is_admin=True,
                     agreement_accepted_at=datetime.utcnow())
        db.add(admin)
        db.commit()
        log.info("默认管理员已创建 -> %s（user_id=%s）(๑•̀ㅂ•́)و✧", DEFAULT_ADMIN_USERNAME, admin.id)
        return {"ok": True, "created": True, "user_id": admin.id}
    except Exception:
        db.rollback()
        log.exception("默认管理员创建失败 (╯°□°）╯︵ ┻━┻")
        return {"ok": False, "message": "默认管理员创建失败"}


def register_user(db: Session, username: str, password: str, email: str,
                  agreement_accepted: bool = False, agreement_version: str = "",
                  client_ip: str = "") -> dict:
    if not _rate_limit(f"reg:ip:{client_ip}", *_REGISTER_LIMIT):
        log.warning("限流拦截 -> register ip=%s (。•́︿•̀。)", client_ip)
        return {"ok": False, "message": "操作太频繁啦，让服务器缓一缓，一小时后再试吧 (。•́︿•̀。)"}
    if not agreement_accepted:
        return {"ok": False, "message": "请先阅读并勾选同意隐私协议与用户服务条款"}
    privacy_meta = doc_service.get_doc_meta("privacy-policy")
    current_version = (privacy_meta or {}).get("version") or ""
    if not current_version or agreement_version != current_version:
        return {"ok": False, "message": "协议版本已更新，请重新阅读并勾选同意后再注册"}
    existing = db.query(User).filter(User.email == email).first()
    if existing and existing.is_active:
        log.info("注册拒绝 -> 邮箱已被激活账号占用（ip=%s）(´･ω･`)", client_ip)
        return {"ok": False, "message": "这个邮箱已经有主人啦，回忆一下直接去登录吧 (¬‿¬)"}
    name_owner = db.query(User).filter(User.username == username).first()
    if name_owner and (not existing or name_owner.id != existing.id):
        log.info("注册拒绝 -> 用户名已被占用（ip=%s）(´･ω･`)", client_ip)
        return {"ok": False, "message": "这个用户名已经被占啦，换一个试试 (¬‿¬)"}
    token = secrets.token_urlsafe(32)
    agreed_at = datetime.utcnow()
    if existing:
        existing.username = username
        existing.password_hash = hash_password(password)
        existing.verify_token = token
        existing.verify_expires = _expires(TOKEN_TTL_SECONDS)
        existing.agreement_accepted_at = agreed_at
        existing.agreement_version = agreement_version
    else:
        user = User(
            email=email,
            username=username,
            password_hash=hash_password(password),
            is_active=False,
            verify_token=token,
            verify_expires=_expires(TOKEN_TTL_SECONDS),
            agreement_accepted_at=agreed_at,
            agreement_version=agreement_version,
        )
        db.add(user)
    db.commit()
    log.info("注册入库 -> user=%s（ip=%s，协议版本=%s）(๑•̀ㅂ•́)و✧",
             username, client_ip, agreement_version)
    url = f"{FRONTEND_BASE_URL}/auth/verify?token={token}"
    sent = email_service.send_email(
        email, "[安答-Anda]账号激活",
        f"<p>点击链接激活账号（15分钟内有效）：</p><p><a href='{url}'>{url}</a></p>",
    )
    log.info("激活邮件 -> user=%s 发送%s", username, "成功" if sent else "失败（开发模式将回传链接）")
    if sent:
        return {"ok": True, "message": "注册成功啦！请查收邮箱里的激活邮件 ヾ(≧▽≦*)o"}
    return {"ok": True, "message": f"注册成功（开发模式：邮件未配置，请复制链接完成激活）ヾ(≧▽≦*)o {url}"}


def verify_user(db: Session, token: str) -> bool:
    # 只认激活链路自己的 verify_expires，与重置链路互不干扰
    user = db.query(User).filter(User.verify_token == token).first()
    if not user or not user.verify_expires or user.verify_expires < datetime.utcnow():
        log.info("激活失败 -> token 无效或已过期 (＞﹏＜)")
        return False
    user.is_active = True
    user.verify_token = ""
    user.verify_expires = None
    db.commit()
    log.info("激活成功 -> user=%s ヾ(≧▽≦*)o", user.username)
    return True


def login(db: Session, username: str, password: str, client_ip: str = "") -> dict:
    if not _rate_limit(f"login:u:{client_ip}:{username}", *_LOGIN_LIMIT) \
            or not _rate_limit(f"login:ip:{client_ip}", *_LOGIN_IP_LIMIT):
        log.warning("限流拦截 -> login user=%s（ip=%s）(。•́︿•̀。)", username, client_ip)
        return {"ok": False, "message": "尝试次数太多啦，先歇一歇，5 分钟后再试 (｡•́︿•̀｡)"}
    user = db.query(User).filter(User.username == username).first()
    if not user:
        log.info("登录失败 -> 用户名不存在 user=%s（ip=%s）(＞﹏＜)", username, client_ip)
        return {"ok": False, "message": "没有这个用户名哦，先去注册一个吧 (´･ω･`)"}
    if not user.is_active:
        log.info("登录失败 -> 账号未激活 user=%s（ip=%s）(＞﹏＜)", username, client_ip)
        return {"ok": False, "message": "账号还没激活呢，去邮箱翻翻激活邮件吧 (´・ω・`) 没收到的话，用同一邮箱重新提交注册即可重发"}
    if not verify_password(password, user.password_hash):
        log.info("登录失败 -> 密码错误 user=%s（ip=%s）(＞﹏＜)", username, client_ip)
        return {"ok": False, "message": "密码不对哦，再回忆一下 (๑•́ ₃ •̀๑) 实在想不起来就走忘记密码通道~"}
    token = secrets.token_urlsafe(32)
    user.session_token = _token_digest(token)   # 库里只存哈希，明文仅返回给用户本人
    user.session_expires = _expires(SESSION_TTL_SECONDS)
    db.commit()
    log.info("登录成功 -> user=%s（ip=%s）ヾ(≧▽≦*)o", username, client_ip)
    return {"ok": True, "message": "登录成功啦！ヾ(≧▽≦*)o", "token": token,
            "expires_in": SESSION_TTL_SECONDS, "is_admin": is_admin(user)}


def logout_user(db: Session, authorization: Optional[str]) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        return
    user = db.query(User).filter(User.session_token == _token_digest(authorization[7:])).first()
    if user:
        user.session_token = ""
        user.session_expires = None
        db.commit()


def delete_account(db: Session, user: User, password: str) -> dict:
    # 注销是不可逆操作：先验密码，再把用户和全部关联数据一并清掉（一个都不能留 (。•́︿•̀。)）
    if not _rate_limit(f"delete:u:{user.id}", *_DELETE_LIMIT):
        log.warning("限流拦截 -> delete_account user_id=%s", user.id)
        return {"ok": False, "message": "密码验证次数太多啦，5 分钟后再试 (｡•́︿•̀｡)"}
    if not verify_password(password or "", user.password_hash):
        log.info("注销失败 -> 密码错误 user_id=%s (＞﹏＜)", user.id)
        return {"ok": False, "message": "密码不对哦，再核对一下吧 (๑•́ ₃ •̀๑)"}

    user_id, username = user.id, user.username
    try:
        db.query(ChatMessage).filter(ChatMessage.user_id == user_id).delete(synchronize_session=False)
        db.query(Reminder).filter(Reminder.user_id == user_id).delete(synchronize_session=False)
        db.query(Memo).filter(Memo.user_id == user_id).delete(synchronize_session=False)
        db.query(Course).filter(Course.user_id == user_id).delete(synchronize_session=False)
        db.delete(user)
        db.commit()
    except Exception:
        db.rollback()
        log.exception("注销账号失败 -> user_id=%s (╯°□°）╯︵ ┻━┻", user_id)
        return {"ok": False, "message": "账号注销失败了 (╯°□°）╯︵ ┻━┻ 请稍后再试"}

    # 数据库清完后再尽力删云盘文件：文件删失败也不能把已完成的注销说成失败，只记日志
    user_dir = Path(UPLOAD_DIR) / str(user_id)
    try:
        if user_dir.is_dir():
            shutil.rmtree(user_dir)
    except Exception as exc:
        log.warning("注销后云盘文件清理失败 -> user_id=%s dir=%s：%s (＞﹏＜)", user_id, user_dir, exc)

    log.info("账号注销成功 -> user=%s user_id=%s（关联数据与文件已清理）", username, user_id)
    return {"ok": True, "message": "账号已注销，聊天记录、日程、备忘和云盘文件都清空啦"}


def resolve_session_user(db: Session, authorization: Optional[str]) -> Optional[User]:
    """按 Bearer token 查当前用户；无效/过期返回 None，不抛异常（供中间件注入用户上下文用）。"""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    user = db.query(User).filter(User.session_token == _token_digest(authorization[7:])).first()
    if not user or not user.session_expires or user.session_expires < datetime.utcnow():
        return None
    return user


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Optional[User]:

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="你还未登录哟~")
    user = resolve_session_user(db, authorization)
    if not user:
        raise HTTPException(status_code=401, detail="登录凭证过期了呀~ 请重新登录吧 ^-v-")
    return user


def update_profile(db: Session, user: User, username: Optional[str] = None, email: Optional[str] = None, password: Optional[str] = None) -> dict:
    if username and username != user.username:
        if db.query(User).filter(User.username == username).first():
            return {"ok": False, "message": "这个用户名已经被占啦，换一个试试 (¬‿¬)"}
        user.username = username
    if email and email != user.email:
        if db.query(User).filter(User.email == email).first():
            return {"ok": False, "message": "这个邮箱已经有主人啦 (¬‿¬)"}
        user.email = email
    if password:
        user.password_hash = hash_password(password)
    try:
        db.commit()
    except Exception:
        # 异常细节只进日志，不给前端回传原文，避免泄露内部实现（家丑不外扬 (¬‿¬)）
        db.rollback()
        log.exception("更新资料失败 user_id=%s (╯°□°）╯︵ ┻━┻", user.id)
        return {"ok": False, "message": "更新失败了 (╯°□°）╯︵ ┻━┻ 请稍后再试"}
    return {"ok": True, "message": "更新成功啦！(๑•̀ㅂ•́)و✧"}


def forgot_password(db: Session, email: str, client_ip: str = "") -> dict:
    # 防邮箱枚举：无论是否注册，对外统一文案；防轰炸：IP 与邮箱双重限流
    if not _rate_limit(f"fp:ip:{client_ip}", *_FORGOT_LIMIT) \
            or not _rate_limit(f"fp:email:{email}", *_FORGOT_EMAIL_LIMIT):
        log.warning("限流拦截 -> forgot_password ip=%s (。•́︿•̀。)", client_ip)
        return {"ok": False, "message": "请求太频繁啦，一小时后再试吧 (。•́︿•̀。)"}
    user = db.query(User).filter(User.email == email).first()
    if not user:
        log.info("忘记密码 -> 邮箱未注册，返回统一文案（ip=%s）(´･ω･`)", client_ip)
        return {"ok": True, "message": _UNIFIED_FORGOT_MSG}
    token = secrets.token_urlsafe(32)
    user.reset_token = token
    user.reset_expires = _expires(TOKEN_TTL_SECONDS)
    db.commit()
    url = f"{FRONTEND_BASE_URL}/pages/reset_password.html?token={token}"
    sent = email_service.send_email(
        email, "[安答-Anda]密码重置",
        f"<p>点击链接重置密码（15分钟有效，仅一次）：</p><p><a href='{url}'>{url}</a></p>",
    )
    log.info("重置邮件 -> user=%s 发送%s", user.username, "成功" if sent else "失败（开发模式将回传链接）")
    if sent:
        return {"ok": True, "message": _UNIFIED_FORGOT_MSG}
    # 开发模式（未配 SMTP）：暴露链接仅限本地调试场景
    return {"ok": True, "message": f"（开发模式：邮件未配置，请复制链接完成重置）(๑•̀ㅂ•́)و✧ {url}"}


def reset_password(db: Session, token: str, new_password: str) -> dict:
    # 只认重置链路自己的 reset_expires；成功后清空全部会话，旧登录态立即失效
    user = db.query(User).filter(User.reset_token == token).first()
    if not user or not user.reset_expires or user.reset_expires < datetime.utcnow():
        log.info("密码重置失败 -> token 无效或已过期 (＞﹏＜)")
        return {"ok": False, "message": "链接无效或已过期啦 (´•̥ω•̥`) 是时候重新申请一次了呢"}
    user.password_hash = hash_password(new_password)
    user.reset_token = ""
    user.reset_expires = None
    user.session_token = ""
    user.session_expires = None
    db.commit()
    log.info("密码重置成功 -> user=%s（旧会话已全部失效）ヾ(≧▽≦*)o", user.username)
    return {"ok": True, "message": "密码重置成功，用新密码登录吧 (๑•̀ㅂ•́)و✧"}
