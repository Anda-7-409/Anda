from contextlib import asynccontextmanager
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path

from .database import init_db, close_db

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

# 后端日志：控制台 + 文件双写（anda.* 全家桶：Agent 链路 / 模型路由 / 工具 / 鉴权 / 上传）；
# uvicorn 自带 logger 不向 root 传播，不会重复输出。文件按 2MB 轮转，保留 3 份历史
_LOG_FMT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
try:
    _log_dir = Path(__file__).parent.parent / "Data" / "logs"
    _log_dir.mkdir(parents=True, exist_ok=True)
    _fh = RotatingFileHandler(_log_dir / "backend.log", maxBytes=2 * 1024 * 1024,
                              backupCount=3, encoding="utf-8")
    _fh.setFormatter(logging.Formatter(_LOG_FMT))
    logging.basicConfig(level=logging.INFO, format=_LOG_FMT, handlers=[logging.StreamHandler(), _fh])
except Exception:
    logging.basicConfig(level=logging.INFO, format=_LOG_FMT)
# 降噪：watchfiles 的 change detected 刷屏（Data 目录的日志/数据库写入每次都报）
# 与 httpx 每次模型请求一条的请求日志，对我们排查没用，压到 WARNING（不然日志分分钟胖成猪 (。•́︿•̀。)）
logging.getLogger("watchfiles.main").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
# .env 加载统一由 Backend/config._load_env 负责（上面 import 链已触发），此处不再重复加载

# Termux 精简版：前端是纯静态 HTML/JS，直接由后端托管，单端口对外，不再需要 Vite / Node。
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "Frontend"

def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()
        # 模型可用性检测已改为“首次配置自动执行一次 + 设置页手动触发”，不再启动后台轮询
        yield
        close_db()
    # 把 Swagger UI 挪到 /api-docs，避免占用业务接口 /docs
    app = FastAPI(title="Anda API", version="0.0.1", lifespan=lifespan,
                  docs_url="/api-docs", redoc_url="/api-redoc")

    @app.middleware("http")
    async def inject_user_model_config(request, call_next):
        # 每个请求按 token 找到用户，把该用户的模型与技能工具配置分别注入上下文；
        # 未登录请求沿用全局内置模型与默认技能设置。
        from AI import model_router, orchestrator
        from .database import SessionLocal
        from .service import auth_service, user_model_config_service, user_tool_config_service

        model_token = None
        tool_token = None
        db = SessionLocal()
        try:
            user = auth_service.resolve_session_user(db, request.headers.get("authorization"))
            if user:
                model_config = user_model_config_service.get_config(db, user.id)
                tool_config = user_tool_config_service.get_config(db, user.id)
                model_token = model_router.set_user_context(model_config)
                tool_token = orchestrator.set_tool_context(tool_config)
        finally:
            db.close()

        try:
            return await call_next(request)
        finally:
            if tool_token is not None:
                orchestrator.reset_tool_context(tool_token)
            if model_token is not None:
                model_router.reset_user_context(model_token)

    register_routes(app)
    @app.get("/health")
    def health():
        from AI import model_router
        from tool import web_search
        return {"code": 0, "message": "ok",
                "data": {"service": "anda-api", "models": model_router.status(),
                         "search": web_search.status(),
                         "note": "models.ok 为最近一次低频探活结果（仅 chat 能力模型每5分钟探活一次，"
                                 "其余能力为配置检查）；checked_at 为最近探活时间，未探活则为 null"}}
    # 静态托管放最后：上面的 API 路由先匹配，前端页面与静态资源落到根路径。
    if FRONTEND_DIR.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app

def register_routes(app: FastAPI):
    from .routes import auth, agent, schedule, upload, memo, reminder, nav, settings, docs
    app.include_router(auth.router, prefix="/auth")
    app.include_router(agent.router, prefix="/agent")
    app.include_router(schedule.router, prefix="/schedule")
    app.include_router(upload.router, prefix="/upload")
    app.include_router(memo.router, prefix="/memo")
    app.include_router(reminder.router, prefix="/reminder")
    app.include_router(nav.router, prefix="/nav")
    app.include_router(settings.router, prefix="/settings")
    app.include_router(docs.router, prefix="/docs")


app = create_app()

if __name__ == "__main__":
    import uvicorn
    # .env 里 PORT= 空值时按默认端口处理，避免 int("") 直接崩在启动阶段
    uvicorn.run("Backend.app:app", host="0.0.0.0",
                port=int(os.environ.get("PORT") or "8000"), reload=False)
    
