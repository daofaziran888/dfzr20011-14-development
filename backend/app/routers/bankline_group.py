"""岸线图组签收单专用接口：相册多选提交、逐条研判、上传回执、待办与未采用图组回查。

路由放在通用资源路由之前注册，避免 ``/api/bankline/receipts`` 被
``/api/{module}/{entry_id}`` 抢先按整数 id 解析。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.services.bankline import BanklineService
from app.services.bankline_photo_group import BanklinePhotoGroupService
from app.store import store

router = APIRouter(prefix="/api", tags=["岸线图组签收"])

group_service = BanklinePhotoGroupService()
bankline_service = BanklineService()


@router.post("/bankline/receipts")
def submit_bankline_receipt(payload: dict[str, Any]) -> dict[str, Any]:
    """多选相册三张图提交签收：同记录同日校验、去重、角色取舍、设备待办。"""
    return group_service.submit_group(payload)


@router.get("/bankline/receipts")
def list_bankline_receipts(
    observation_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    items = group_service.list_receipts(observation_id=observation_id, status=status)
    return {"items": items, "total": len(items)}


@router.get("/bankline/receipts/{receipt_id}")
def get_bankline_receipt(receipt_id: int) -> dict[str, Any]:
    entry = store.find(group_service.MODULE, receipt_id)
    if entry is None:
        return {"ok": False, "message": f"签收单 {receipt_id} 不存在", "entry": None}
    return {"ok": True, "entry": entry}


@router.post("/bankline/receipts/{receipt_id}/confirm")
def confirm_bankline_receipt(receipt_id: int) -> dict[str, Any]:
    entry, message = group_service.run_action(receipt_id, "确认签收")
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/bankline/receipts/{receipt_id}/upload")
def update_receipt_upload(receipt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    photo_id = payload.get("photo_id") or payload.get("照片号") or payload.get("id")
    state = payload.get("upload_state") or payload.get("上传状态") or "已上传"
    entry, message = group_service.update_upload(
        receipt_id,
        photo_id,
        str(state),
        device_id=payload.get("device_id") or payload.get("设备编号"),
        receipt_state=payload.get("receipt_state") or payload.get("回执状态"),
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/bankline/receipts/{receipt_id}/ack")
def acknowledge_receipt(receipt_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    state = "已回执"
    if payload:
        state = str(payload.get("receipt_state") or payload.get("回执状态") or "已回执")
    entry, message = group_service.acknowledge(receipt_id, state)
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.get("/bankline/receipts/{receipt_id}/device-todos")
def receipt_device_todos(receipt_id: int) -> dict[str, Any]:
    receipt = store.find(group_service.MODULE, receipt_id)
    if receipt is None:
        return {"ok": False, "message": f"签收单 {receipt_id} 不存在", "items": []}
    return {"ok": True, "items": receipt.get("设备待办", [])}


@router.get("/bankline/unused-groups")
def list_unused_groups(observation_id: int | None = Query(default=None)) -> dict[str, Any]:
    items = group_service.unused_groups(observation_id)
    return {"items": items, "total": len(items)}


@router.get("/bankline/pending-reviews")
def list_pending_reviews() -> dict[str, Any]:
    items = group_service.pending_reviews()
    return {"items": items, "total": len(items)}


@router.get("/bankline/device-todos")
def list_device_todos(device_id: str | None = Query(default=None)) -> dict[str, Any]:
    items = group_service.device_todos(device_id)
    return {"items": items, "total": len(items)}


@router.get("/bankline/{bankline_id}/receipts")
def bankline_receipts(bankline_id: int) -> dict[str, Any]:
    items = group_service.list_receipts(observation_id=bankline_id)
    evidence = group_service.evidence_for_observation(bankline_id)
    return {"items": items, "total": len(items), "evidence": evidence}


@router.get("/bankline/{bankline_id}/photos")
def bankline_photos(bankline_id: int) -> dict[str, Any]:
    return {"items": bankline_service.get_bankline_photos(bankline_id), "total": len(
        bankline_service.get_bankline_photos(bankline_id)
    )}


@router.post("/bankline/{bankline_id}/register")
def register_bankline_with_group(bankline_id: int) -> dict[str, Any]:
    """从岸线列表页打开原观测后办理「登记岸线」：由签收单完成三张照片绑定。"""
    entry, message = bankline_service.run_action(bankline_id, "登记岸线")
    return {"ok": entry is not None, "message": message, "entry": entry}
