"""设备待办领域服务：岸线图组中未传完/上传失败的照片指回原设备待办。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class DeviceTodoService(BaseModuleService):
    MODULE = "device_todo"
    ENTITY = "设备待办"
    OPERATION_TERM = "处理待办"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "设备编号",
        "关联照片号",
        "待办类型",
        "观测编号",
        "签收单编号",
        "创建时间",
        "登记编号",
        "负责人",
        "生效版本",
        "备注说明",
    ]
    REQUIRED_FIELDS = ["设备编号", "关联照片号", "待办类型"]
    STATUS_ORDER = ["待上传", "待核办", "已完成", "已撤回"]
    ACTION_RULES = {
        "标记已完成": "已完成",
        "标记待核办": "待核办",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
