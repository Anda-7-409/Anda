import logging

log = logging.getLogger("anda.health")


def start():
    """兼容旧调用：自动后台探活已停用，不再启动线程。"""
    log.info("自动模型探活已停用：改为用户首次保存配置时检测一次，或设置页手动检测")


def probe_once():
    """保留一次性检测入口；实际按用户持久化由 Backend.service.user_model_config_service.probe_models 负责。"""
    from AI import model_router
    return model_router.probe_down()
