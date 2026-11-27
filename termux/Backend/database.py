from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker
from Backend.config import APP_DB_PATH, Data_Dir

engine = create_engine(
    f"sqlite:///{APP_DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False, "timeout": 30},
    echo=False,
)

@event.listens_for(engine, "connect")
def _sqlite_pragma(dbapi_conn, _):
    # WAL 允许读写并发；busy_timeout 让写锁竞争时等待而非立刻抛 database is locked——SQLite 并发写锁库这事儿，别问我怎么知道的 (。•́︿•̀。)
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def _migrate_user_columns():
    # 旧库升级：token_expires 已拆分为 verify_expires / reset_expires，缺列则补（老库没这列，查询当场去世 (＞﹏＜)）
    with engine.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(user)"))}
        for col in ("verify_expires", "reset_expires", "agreement_accepted_at"):
            if col not in cols:
                conn.execute(text(f"ALTER TABLE user ADD COLUMN {col} DATETIME"))
        if "agreement_version" not in cols:
            conn.execute(text("ALTER TABLE user ADD COLUMN agreement_version VARCHAR(32)"))
        conn.commit()

def _migrate_user_model_config_columns():
    # 旧库升级：用户级模型配置新增探活结果与排序分字段
    with engine.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(user_model_config)"))}
        for col in ("probe_state", "calling_times"):
            if col not in cols:
                conn.execute(text(f"ALTER TABLE user_model_config ADD COLUMN {col} TEXT DEFAULT '{{}}'"))
        if "probed_at" not in cols:
            conn.execute(text("ALTER TABLE user_model_config ADD COLUMN probed_at DATETIME"))
        if "system_kb_enabled" not in cols:
            conn.execute(text("ALTER TABLE user_model_config ADD COLUMN system_kb_enabled BOOLEAN DEFAULT 1"))
        conn.commit()

def init_db():
    Data_Dir.mkdir(parents=True, exist_ok=True)
    from Backend.models import user, schedule, schedule_config, memo, reminder, chat, model_config, user_knowledge, user_tool
    Base.metadata.create_all(bind=engine)
    _migrate_user_columns()
    _migrate_user_model_config_columns()
    print(f"[database] 数据库已就绪 (๑•̀ㅂ•́)و✧ {APP_DB_PATH.as_posix()}")

def close_db():
    engine.dispose()
    print("[database] 数据库已关闭 (´･ω･`)")
