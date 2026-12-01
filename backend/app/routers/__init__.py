"""业务路由汇总：专用图组签收路由优先注册，通用资源路由负责各模块 CRUD。"""
from __future__ import annotations

from app.routers import bankline_group, resource

ROUTERS = [bankline_group, resource]
