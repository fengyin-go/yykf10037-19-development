"""业务路由汇总：跨班交班路由 + 通用资源路由 + 跨模块协同路由。"""
from __future__ import annotations

from app.routers import handover, resource, cross_module

# 固定前缀的 handover 必须排在通用资源路由之前。
ROUTERS = [handover, resource, cross_module]
