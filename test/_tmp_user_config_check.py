import os
import sys

sys.path.insert(0, os.getcwd())

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from Backend.database import Base
from Backend.models.model_config import UserModelConfig
from Backend.service import user_model_config_service as svc
from AI import model_router

engine = create_engine("sqlite:///:memory:")
Base.metadata.create_all(engine)
db = sessionmaker(bind=engine)()

os.environ.pop("GLM_API_KEY", None)
view = svc.get_view(db, 1)["data"]
models = [dict(m) for m in view["models"]]
for m in models:
    if m["model_id"] == "glm-4.7-flash":
        m["enabled"] = False
        m["ability_weights"]["chat"] = 1

models.append({
    "model_id": "custom-test",
    "provider": "custom",
    "endpoint": "https://example.com/v1/chat/completions",
    "model_name": "test-model",
    "api_key_env": "CUSTOM_TEST_API_KEY",
    "timeout": 90,
    "ability_weights": {"chat": 7},
    "enabled": True,
    "custom": True,
})

res = svc.save_config(db, 1, models, {
    "GLM_API_KEY": "sk-user1",
    "CUSTOM_TEST_API_KEY": "sk-custom",
})
print("save:", res["ok"])

v1 = svc.get_view(db, 1)["data"]
v2 = svc.get_view(db, 2)["data"]
m1 = next(m for m in v1["models"] if m["model_id"] == "glm-4.7-flash")
m2 = next(m for m in v2["models"] if m["model_id"] == "glm-4.7-flash")
k1 = next(k for k in v1["api_keys"] if k["env_key"] == "GLM_API_KEY")
k2 = next(k for k in v2["api_keys"] if k["env_key"] == "GLM_API_KEY")
print("u1 disabled / weight:", m1["enabled"], m1["ability_weights"]["chat"])
print("u2 disabled / weight:", m2["enabled"], m2["ability_weights"]["chat"])
print("u1 custom:", any(m["model_id"] == "custom-test" for m in v1["models"]))
print("u2 custom:", any(m["model_id"] == "custom-test" for m in v2["models"]))
print("u1 key configured:", k1["configured"])
print("u2 key configured:", k2["configured"])

token = model_router.set_user_context(svc.get_config(db, 1))
u1_model = model_router.model("glm-4.7-flash")
print("router u1 enabled/weight/key:", u1_model["enabled"], u1_model["ability_weights"]["chat"], model_router._api_key(u1_model))
print("router u1 custom:", model_router.model("custom-test")["model_id"])
model_router.reset_user_context(token)
global_model = model_router.model("glm-4.7-flash")
print("router global enabled/weight:", global_model["enabled"], global_model["ability_weights"]["chat"])
