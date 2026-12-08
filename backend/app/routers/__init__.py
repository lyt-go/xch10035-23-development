"""业务路由汇总：固定路径/跨模块/终测交割路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from app.routers import cross_module, final_delivery, resource

ROUTERS = [cross_module, final_delivery, resource]
