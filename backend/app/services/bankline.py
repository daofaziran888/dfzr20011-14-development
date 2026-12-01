"""岸线变化领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

「登记岸线」不再只改状态：必须存在一张已确认、齐套且未混用的岸线图组
签收单，登记时把图组中的全景/近景/标识三张照片一次性绑定到本观测，
实际新增三条 ``photo_of_bankline`` 关联。缺件或两组混用时拒绝办结。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.bankline_photo_group import BanklinePhotoGroupService
from app.store import store


class BanklineService(BaseModuleService):
    MODULE = "bankline"
    ENTITY = "岸线记录"
    OPERATION_TERM = "登记岸线"
    ACTION_HOLD = None
    LIST_FIELDS = ["观测点位", "变化类型", "变化幅度", "记录日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["观测点位", "变化类型", "变化幅度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记岸线": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "登记岸线":
            return self._register_with_photo_group(entry_id)
        return super()._run_action(entry_id, action)

    def _register_with_photo_group(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        group_service = BanklinePhotoGroupService()
        receipts = group_service.list_receipts(observation_id=entry_id)
        receipt = group_service.accepted_for_observation(entry_id, shoot_date=entry.get("记录日期"))
        if not receipts:
            # 兼容没有图组签收单的历史数据：仍允许原有登记流程。
            entry, message = super()._run_action(entry_id, "登记岸线")
            return entry, message
        if receipt is None:
            return None, (
                "该岸线观测已有图组签收单，但没有已确认的完整图组"
                "（缺件、上传失败或两组混用），本条观测还不能办结"
            )

        photo_ids = list(receipt.get("选中照片号") or [])
        blockers = BanklinePhotoGroupService._confirmation_blockers(receipt)
        if len(photo_ids) != 3 or blockers:
            reason = "、".join(blockers) if blockers else "图组不是三张不同照片"
            return None, f"岸线图组缺件或两组混用（{reason}），本条观测还不能办结"

        # 登记前已有的影像绑定（巡护员办理的原有绑定）计入存量，
        # 图组三张照片通过 INSERT OR IGNORE 幂等补齐，统计本次新增。
        existing = {
            ref["source_id"]
            for ref in store.get_refs_to("bankline", entry_id, "photo_of_bankline")
        }
        added_ids = [pid for pid in photo_ids if pid not in existing]
        for pid in photo_ids:
            store.link_photo_to_bankline(pid, entry_id)

        entry, message = super()._run_action(entry_id, "登记岸线")
        if entry is not None:
            entry["图组签收单"] = receipt.get("登记编号")
            entry["绑定照片号"] = photo_ids
            entry["本次新增影像关联"] = len(added_ids)
            message = (
                f"{message}；图组 {receipt.get('登记编号')} 的三张照片已成为有效证据，"
                f"实际新增 {len(added_ids)} 条影像关联"
            )
        return entry, message

    def get_bankline_photos(self, bankline_id: int) -> list[dict[str, Any]]:
        """获取绑定到岸线变化记录的现场影像。"""
        return store.get_bankline_photos(bankline_id)
