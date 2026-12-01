"""岸线图组签收单领域服务。

业务规则（对应本轮岸线复测签收）：

1. 只有同一岸线观测记录、同一拍摄日的照片才能组成一张签收图组；
2. 图组固定三个角色：全景（远景）、近景（护坡近照）、标识（桩牌）；
3. 同一照片号在一张签收单里只计一次，不能把同一张照片算成三个角色；
   相册里重复进入两次的同一张护坡近照，在签收中仍只对应一个照片号；
4. 同一角色的多张不同照片（例如两队各自拍到的等效桩牌）至多一张进入
   本次图组，其余照片保留自己的记录并作为「未采用图组」可回查；
5. 照片未传完 / 上传失败 / 混入第二组时，签收单只能留在「待核办」，
   并生成指回原设备的待办；完整图组确认前，临时结果不算完成；
6. 同一观测同一拍摄日只采用第一张齐套图组，后续完整图组记为「未采用」；
7. 岸线记录执行「登记岸线」时，从已确认签收单一次性绑定三张照片，
   实际新增三条 ``photo_of_bankline`` 关联；缺件或两组混用则不能办结。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 三个固定图组角色，顺序即签收证据顺序。
ROLE_ORDER: tuple[str, ...] = ("全景", "近景", "标识")

ROLE_ALIASES: dict[str, str] = {
    "全景": "全景",
    "全景照": "全景",
    "护坡全景": "全景",
    "远景": "全景",
    "远景照": "全景",
    "全貌": "全景",
    "panorama": "全景",
    "近景": "近景",
    "近照": "近景",
    "护坡近景": "近景",
    "护坡近照": "近景",
    "特写": "近景",
    "closeup": "近景",
    "标识": "标识",
    "标识照": "标识",
    "标识牌": "标识",
    "桩牌": "标识",
    "桩牌照": "标识",
    "界桩": "标识",
    "marker": "标识",
}

RECEIVED_STATES = {"已上传", "已传完", "上传完成", "已送达", "已确认", "上传成功"}
FAILED_STATES = {"上传失败", "同步失败", "发送失败", "失败"}
PENDING_STATES = {
    "未上传",
    "待上传",
    "上传中",
    "已中断",
    "上传未完成",
    "没传完",
    "排队中",
}

# 签收单状态：草稿 → 待确认（齐套待确认）/ 待核办（缺件、失败、混用）
# → 已确认（可用于登记岸线）；竞争图组记为未采用；撤回为终态。
STATUS_ORDER = ["草稿", "待确认", "待核办", "已确认", "未采用", "已撤回"]


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    # 兼容 "PHOT-0002" 之外的纯数字照片号；带前缀的编号取末尾数字。
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return None
    return int(digits)


def canonical_role(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in ROLE_ORDER:
        return text
    lowered = text.lower()
    if lowered in ROLE_ALIASES:
        return ROLE_ALIASES[lowered]
    return ROLE_ALIASES.get(text)


def infer_role_from_photo(photo: dict[str, Any] | None) -> str | None:
    if not photo:
        return None
    text = " ".join(
        str(photo.get(field, ""))
        for field in ("图片描述", "分类标签", "备注说明", "拍摄位置")
    )
    # 标识/桩牌特征优先，避免“桩牌旁的护坡”被误判为近景。
    if any(key in text for key in ("桩", "标识", "界桩", "标牌")):
        return "标识"
    if any(key in text for key in ("全景", "远景", "全貌")):
        return "全景"
    if any(key in text for key in ("近景", "近照", "特写", "护坡")):
        return "近景"
    return None


def upload_state_is_received(state: Any) -> bool:
    text = str(state or "").strip()
    if text in FAILED_STATES or text in PENDING_STATES:
        return False
    if text in RECEIVED_STATES:
        return True
    # 未声明上传状态时，相册中已登记的照片视为已收到。
    return True


class BanklinePhotoGroupService(BaseModuleService):
    MODULE = "bankline_photo_group"
    ENTITY = "岸线图组签收单"
    OPERATION_TERM = "签收图组"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "观测编号",
        "图组编号",
        "提交设备",
        "拍摄日",
        "照片号",
        "照片数",
        "签收结果",
        "登记编号",
        "负责人",
        "生效版本",
        "备注说明",
    ]
    REQUIRED_FIELDS = ["观测编号", "图组编号", "提交设备", "拍摄日"]
    ACTION_RULES = {
        "确认签收": "已确认",
        "提交确认": "待确认",
        "标记待核办": "待核办",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ──────────────────────────────────────────────────────────────
    # 图组提交与逐条研判
    # ──────────────────────────────────────────────────────────────

    def submit_group(self, payload: dict[str, Any]) -> dict[str, Any]:
        """接收一次相册多选提交，完成同记录/同日校验、去重、角色取舍和待办登记。"""
        payload = payload or {}
        observation_id = as_int(
            payload.get("observation_id")
            or payload.get("观测记录")
            or payload.get("观测记录ID")
            or payload.get("bankline_id")
        )
        bankline = store.find("bankline", observation_id) if observation_id else None
        if bankline is None:
            return {
                "ok": False,
                "message": f"岸线观测记录 {observation_id} 不存在，无法组成签收图组",
                "entry": None,
                "receipt_id": None,
                "duplicate": False,
                "selected_photo_ids": [],
                "excluded_photo_ids": [],
                "deduped_photo_ids": [],
                "missing_roles": list(ROLE_ORDER),
                "pending_todos": [],
                "unused_groups": [],
            }

        shoot_date = str(
            payload.get("shoot_date")
            or payload.get("拍摄日")
            or payload.get("拍摄日期")
            or bankline.get("记录日期")
            or ""
        ).strip()[:10]

        group_key = str(
            payload.get("group_key")
            or payload.get("图组编号")
            or payload.get("组号")
            or payload.get("group_id")
            or f"BPG-{observation_id}-{shoot_date or 'NODATE'}"
        ).strip()
        device_id = str(
            payload.get("device_id")
            or payload.get("设备编号")
            or payload.get("提交设备")
            or payload.get("device")
            or "未登记设备"
        ).strip()
        operator = str(payload.get("operator") or payload.get("负责人") or bankline.get("负责人") or device_id).strip()
        remark = str(payload.get("remark") or payload.get("备注") or "").strip()
        upload_failed = bool(payload.get("upload_failed") or payload.get("上传失败"))
        ack_delayed = bool(
            payload.get("ack_delayed")
            or payload.get("回执迟到")
            or payload.get("hold_receipt")
            or payload.get("压住回执")
        )
        require_confirmation = bool(payload.get("require_confirmation") or payload.get("需确认"))

        raw_items = (
            payload.get("selections")
            or payload.get("photos")
            or payload.get("图组")
            or payload.get("照片")
            or payload.get("items")
            or []
        )
        if not isinstance(raw_items, list):
            raw_items = []

        members = self._parse_members(raw_items, shoot_date, group_key, device_id)
        if not shoot_date:
            dates = {m["shot_date"] for m in members if m["shot_date"]}
            shoot_date = next(iter(dates)) if len(dates) == 1 else ""

        # 同一照片号重复进入：只保留第一次出现的记录；重复号去重后回传。
        seen: set[int] = set()
        deduped: list[int] = []
        unique_members: list[dict[str, Any]] = []
        for member in members:
            pid = member["photo_id"]
            if pid in seen:
                if pid not in deduped:
                    deduped.append(pid)
                continue
            seen.add(pid)
            unique_members.append(member)

        # 未显式给出角色时，按选择顺序补齐三个角色槽。
        filled_roles = {m["role"] for m in unique_members if m["role"]}
        for member in unique_members:
            if not member["role"]:
                for role in ROLE_ORDER:
                    if role not in filled_roles:
                        member["role"] = role
                        filled_roles.add(role)
                        break

        # 同一记录同一拍摄日校验：照片日期必须与签收拍摄日一致。
        date_mismatch = [
            m for m in unique_members
            if shoot_date and m["shot_date"] and m["shot_date"] != shoot_date
        ]
        # 混入第二组：成员自带的图组号/设备与本次提交图组不一致。
        mixed_keys = sorted({
            str(m["group_key"]) for m in unique_members
            if m["group_key"] and m["group_key"] != group_key
        })
        mixed_devices = sorted({
            str(m["device_id"]) for m in unique_members
            if m["device_id"] and device_id and m["device_id"] != device_id
        })
        mixed = bool(mixed_keys or mixed_devices)

        selected_members, excluded = self._choose_role_members(unique_members)
        missing_roles = [r for r in ROLE_ORDER if r not in {m["role"] for m in selected_members}]
        selected_ids = [m["photo_id"] for m in selected_members]
        selected_unuploaded = [m for m in selected_members if not m["uploaded"]]
        all_unuploaded = [m for m in unique_members if not m["uploaded"]]
        member_failed = any(m["upload_state"] in FAILED_STATES for m in unique_members)
        upload_failed = upload_failed or member_failed

        # 回条迟到 / 重传：同一设备同一图组号幂等返回原签收单。
        existing = self._find_submission(observation_id, group_key, device_id, shoot_date)
        if existing is not None:
            updated = existing
            if ack_delayed:
                with store.edit(self.MODULE) as db:
                    rows = store.rows(self.MODULE)
                    target = next((r for r in rows if r["id"] == existing["id"]), existing)
                    target["回执状态"] = "回执未达"
                    target["待回执"] = True
                    updated = target
            else:
                with store.edit(self.MODULE):
                    rows = store.rows(self.MODULE)
                    target = next((r for r in rows if r["id"] == existing["id"]), existing)
                    if target.get("回执状态") != "已回执":
                        target["回执状态"] = "已回执（迟到）"
                        target["待回执"] = False
                        target["迟到回执"] = True
                    updated = target
            return {
                "ok": True,
                "message": f"图组 {group_key} 已受理（回条迟到/重传幂等），签收单 {updated.get('登记编号')} 不重复建单",
                "entry": updated,
                "receipt_id": updated["id"],
                "duplicate": True,
                "selected_photo_ids": list(updated.get("选中照片号") or []),
                "excluded_photo_ids": [e.get("photo_id") for e in updated.get("排除照片", [])],
                "deduped_photo_ids": list(updated.get("重复照片") or []),
                "missing_roles": list(updated.get("缺失角色") or []),
                "pending_todos": list(updated.get("设备待办") or []),
                "unused_groups": self.unused_groups(observation_id),
            }

        status, result_label, reason = self._decide_status(
            mixed=mixed,
            upload_failed=upload_failed,
            date_mismatch=date_mismatch,
            missing_roles=missing_roles,
            selected_unuploaded=selected_unuploaded,
            observation_id=observation_id,
            shoot_date=shoot_date,
            group_key=group_key,
            require_confirmation=require_confirmation,
        )

        now = now_text()
        with store.edit(self.MODULE) as db:
            rows = store.rows(self.MODULE)
            receipt_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            entry: dict[str, Any] = {
                "id": receipt_id,
                "status": status,
                "pending": status in ("草稿", "待确认", "待核办"),
                "abnormal": status == "待核办",
                "观测记录ID": observation_id,
                "观测编号": bankline.get("登记编号") or f"BANK-{observation_id:04d}",
                "图组编号": group_key,
                "提交设备": device_id,
                "拍摄日": shoot_date or "—",
                "照片号": "、".join(str(pid) for pid in selected_ids) if selected_ids else "—",
                "照片数": str(len(selected_ids)),
                "签收结果": result_label,
                "登记编号": f"BPGR-{receipt_id:04d}",
                "负责人": operator,
                "生效版本": "v1.0",
                "备注说明": remark or reason,
                "创建时间": now,
                "回执状态": "回执未达" if ack_delayed else "已回执",
                "待回执": bool(ack_delayed),
                "迟到回执": False,
                "上传失败": upload_failed,
                "待核办": status == "待核办",
                "未采用图组": status == "未采用" or mixed,
                "未采用原因": reason if status == "未采用" else ("两组混用：" + "、".join(mixed_keys + mixed_devices) if mixed else ""),
                "混用图组": mixed_keys + mixed_devices,
                "缺失角色": missing_roles,
                "重复照片": deduped,
                "日期不一致照片": [m["photo_id"] for m in date_mismatch],
                "选中照片号": selected_ids,
                "照片明细": [self._public_member(m) for m in selected_members],
                "全部照片": [self._public_member(m) for m in unique_members],
                "排除照片": excluded,
                "设备待办": [],
                "提交批次": [
                    {
                        "批次": 1,
                        "图组编号": group_key,
                        "提交设备": device_id,
                        "照片号": [m["photo_id"] for m in unique_members],
                        "时间": now,
                        "回执": "压住未回" if ack_delayed else "已收到",
                    }
                ],
            }
            rows.append(entry)

            # 未传完 / 上传失败的照片登记到原设备待办，可按设备回指。
            todo_members = list(all_unuploaded)
            if upload_failed:
                todo_pids = {m["photo_id"] for m in todo_members}
                todo_members.extend(m for m in selected_members if m["photo_id"] not in todo_pids)
            entry["设备待办"] = self._sync_device_todos(
                db, entry, bankline, todo_members, operator=operator
            )

        ok = status == "已确认"
        if status == "已确认":
            message = f"签收单 {entry['登记编号']} 齐套：全景/近景/标识各一张，三张照片可用于本轮复测"
        elif status == "未采用":
            message = f"签收单 {entry['登记编号']} 已登记为未采用图组：{reason}"
        else:
            message = f"签收单 {entry['登记编号']} 暂不能办结：{reason}"
        if deduped:
            message += f"；重复进入的照片号 {deduped} 只计一次"
        if excluded:
            message += f"；{len(excluded)} 张同角色照片未进入图组但已留档可回查"

        return {
            "ok": True,  # 提交动作本身受理成功；业务是否可办结看 status
            "message": message,
            "entry": entry,
            "receipt_id": receipt_id,
            "duplicate": False,
            "selected_photo_ids": selected_ids,
            "excluded_photo_ids": [e["photo_id"] for e in excluded],
            "deduped_photo_ids": deduped,
            "missing_roles": missing_roles,
            "pending_todos": entry["设备待办"],
            "unused_groups": self.unused_groups(observation_id),
            "accepted": ok,
        }

    # 兼容命名：签收单创建入口。
    def create_receipt(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.submit_group(payload)

    # ──────────────────────────────────────────────────────────────
    # 上传状态 / 回执
    # ──────────────────────────────────────────────────────────────

    def update_upload(
        self,
        receipt_id: int,
        photo_id: int,
        upload_state: str,
        *,
        device_id: str | None = None,
        receipt_state: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """回传单张照片的上传状态；未传完时同步设备待办。"""
        pid = as_int(photo_id)
        if pid is None:
            return None, "照片号无效"
        with store.edit(self.MODULE) as db:
            row = store.find(self.MODULE, receipt_id)
            if row is None:
                return None, f"签收单 {receipt_id} 不存在"
            matched = False
            for collection in ("照片明细", "全部照片"):
                for member in row.get(collection, []):
                    if int(member["photo_id"]) == pid:
                        member["上传状态"] = upload_state
                        member["uploaded"] = upload_state_is_received(upload_state)
                        if device_id:
                            member["device_id"] = device_id
                        matched = True
            if not matched:
                return None, f"签收单 {receipt_id} 中没有照片号 {pid}"

            if receipt_state is not None:
                row["回执状态"] = receipt_state
                row["待回执"] = receipt_state in ("待回执", "压住", "回执未达")

            selected = row.get("照片明细") or []
            if upload_state in FAILED_STATES:
                row["上传失败"] = True
                row["status"] = "待核办"
                row["pending"] = True
                row["abnormal"] = True
                row["待核办"] = True
                row["签收结果"] = "上传失败，待核办"
                bankline = store.find("bankline", row.get("观测记录ID"))
                todos = self._sync_device_todos(
                    db, row, bankline or {}, [
                        {"photo_id": pid, "device_id": device_id or row.get("提交设备"),
                         "upload_state": upload_state, "uploaded": False}
                    ],
                    operator=row.get("负责人", ""),
                )
                row["设备待办"] = todos
            elif all(m.get("uploaded") for m in selected) and not row.get("缺失角色") and not row.get("混用图组"):
                if row["status"] == "待核办" and not row.get("上传失败"):
                    row["status"] = "待确认"
                    row["pending"] = True
                    row["abnormal"] = False
                    row["待核办"] = False
                    row["签收结果"] = "图组已补齐，待确认"
            return row, f"照片 {pid} 上传状态已更新为「{upload_state}」"

    def acknowledge(self, receipt_id: int, receipt_state: str = "已回执") -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            row = store.find(self.MODULE, receipt_id)
            if row is None:
                return None, f"签收单 {receipt_id} 不存在"
            row["回执状态"] = receipt_state
            row["待回执"] = receipt_state in ("待回执", "压住", "回执未达")
            if receipt_state == "已回执（迟到）":
                row["迟到回执"] = True
            return row, f"签收单 {receipt_id} 回执已登记：{receipt_state}"

    # ──────────────────────────────────────────────────────────────
    # 查询
    # ──────────────────────────────────────────────────────────────

    def list_receipts(
        self,
        *,
        observation_id: int | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(store.rows(self.MODULE))
        if observation_id is not None:
            rows = [r for r in rows if r.get("观测记录ID") == observation_id]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return sorted(rows, key=lambda r: int(r.get("id", 0)), reverse=True)

    def unused_groups(self, observation_id: int | None = None) -> list[dict[str, Any]]:
        """回查未采用 / 混用的图组，以及图组内被同角色取舍留下的照片。"""
        rows = store.rows(self.MODULE)
        result = [
            r for r in rows
            if r.get("status") == "未采用"
            or r.get("未采用图组")
            or r.get("混用图组")
            or r.get("排除照片")
        ]
        if observation_id is not None:
            result = [r for r in result if r.get("观测记录ID") == observation_id]
        return sorted(result, key=lambda r: int(r.get("id", 0)), reverse=True)

    def pending_reviews(self) -> list[dict[str, Any]]:
        """待核办件：缺件、上传失败、两组混用。"""
        return [r for r in store.rows(self.MODULE) if r.get("status") == "待核办"]

    def device_todos(self, device_id: str | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows("device_todo"))
        if device_id:
            rows = [r for r in rows if str(r.get("设备编号")) == str(device_id)]
        return sorted(rows, key=lambda r: int(r.get("id", 0)), reverse=True)

    def accepted_for_observation(
        self,
        observation_id: int,
        shoot_date: str | None = None,
    ) -> dict[str, Any] | None:
        """找到该岸线观测可用于登记的已确认完整图组。"""
        candidates = [
            r for r in store.rows(self.MODULE)
            if r.get("观测记录ID") == observation_id
            and r.get("status") == "已确认"
            and len(r.get("选中照片号") or []) == 3
            and not r.get("缺失角色")
            and not r.get("混用图组")
        ]
        if not candidates:
            return None
        if shoot_date:
            same_day = [r for r in candidates if str(r.get("拍摄日"))[:10] == str(shoot_date)[:10]]
            if same_day:
                candidates = same_day
        return sorted(candidates, key=lambda r: int(r.get("id", 0)), reverse=True)[0]

    def evidence_for_observation(self, observation_id: int) -> dict[str, Any]:
        receipt = self.accepted_for_observation(observation_id)
        if receipt is None:
            return {
                "observation_id": observation_id,
                "ready": False,
                "receipt": None,
                "photo_ids": [],
                "message": "缺少已确认的完整岸线图组签收单",
            }
        return {
            "observation_id": observation_id,
            "ready": True,
            "receipt": receipt,
            "photo_ids": list(receipt.get("选中照片号") or []),
            "message": "图组三张照片可作为该观测的有效证据",
        }

    # ──────────────────────────────────────────────────────────────
    # 通用动作扩展：确认签收必须齐套
    # ──────────────────────────────────────────────────────────────

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "确认签收":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if entry.get("status") == "已确认":
                return entry, f"{self.ENTITY}已确认（幂等）"
            blocked = self._confirmation_blockers(entry)
            if blocked:
                entry["status"] = "待核办"
                entry["pending"] = True
                entry["abnormal"] = True
                entry["待核办"] = True
                entry["签收结果"] = "不能确认：" + "、".join(blocked)
                return None, "完整图组确认前不能作为完成：" + "、".join(blocked)
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["待核办"] = False
            entry["签收结果"] = "图组签收完成"
            entry["办结"] = True
            return entry, "岸线图组已确认签收，三张照片成为本轮复测有效证据"
        entry, message = super()._run_action(entry_id, action)
        if entry is not None and action == "标记待核办":
            entry["abnormal"] = True
            entry["待核办"] = True
            entry["签收结果"] = "人工标记待核办"
        return entry, message

    @staticmethod
    def _confirmation_blockers(entry: dict[str, Any]) -> list[str]:
        blockers: list[str] = []
        if entry.get("缺失角色"):
            blockers.append("缺少角色：" + "、".join(entry["缺失角色"]))
        if entry.get("混用图组"):
            blockers.append("混入第二组")
        if entry.get("上传失败"):
            blockers.append("存在上传失败")
        for member in entry.get("照片明细", []):
            if not member.get("uploaded", True):
                blockers.append(f"照片 {member.get('photo_id')} 未传完")
                break
        if len(entry.get("选中照片号") or []) != 3:
            blockers.append("图组不是三张不同照片")
        return blockers

    # ──────────────────────────────────────────────────────────────
    # 内部工具
    # ──────────────────────────────────────────────────────────────

    def _parse_members(
        self,
        raw_items: list[Any],
        shoot_date: str,
        group_key: str,
        device_id: str,
    ) -> list[dict[str, Any]]:
        members: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_items):
            if isinstance(raw, int):
                parsed: dict[str, Any] = {"photo_id": raw}
            elif isinstance(raw, str) and raw.strip().isdigit():
                parsed = {"photo_id": int(raw.strip())}
            elif isinstance(raw, dict):
                parsed = dict(raw)
            else:
                continue
            pid = as_int(
                parsed.get("photo_id")
                or parsed.get("照片号")
                or parsed.get("id")
                or parsed.get("影像编号")
            )
            if pid is None:
                continue
            photo = store.find("photo", pid)
            role = canonical_role(
                parsed.get("role") or parsed.get("角色") or parsed.get("视角") or parsed.get("照片角色")
            )
            if role is None:
                role = canonical_role(parsed.get("分类标签")) or infer_role_from_photo(photo)
            member_date = str(
                parsed.get("shot_date")
                or parsed.get("拍摄日")
                or parsed.get("拍摄日期")
                or (photo.get("拍摄时间") if photo else "")
                or shoot_date
                or ""
            ).strip()[:10]
            upload_state = str(
                parsed.get("upload_state")
                or parsed.get("上传状态")
                or (photo.get("上传状态") if photo else "")
                or "已上传"
            ).strip()
            uploaded_explicit = parsed.get("uploaded", parsed.get("已上传"))
            if uploaded_explicit is not None:
                if isinstance(uploaded_explicit, bool):
                    uploaded = uploaded_explicit
                else:
                    uploaded = str(uploaded_explicit).strip() in ("true", "1", "是", "已上传", "已传完")
            else:
                uploaded = upload_state_is_received(upload_state)
            member_device = str(
                parsed.get("device_id")
                or parsed.get("设备编号")
                or parsed.get("提交设备")
                or (photo.get("拍摄设备") if photo else "")
                or device_id
            ).strip()
            member_group = str(
                parsed.get("group_key")
                or parsed.get("图组编号")
                or parsed.get("组号")
                or group_key
            ).strip()
            members.append({
                "photo_id": pid,
                "role": role or "",
                "shot_date": member_date,
                "upload_state": upload_state,
                "uploaded": uploaded,
                "device_id": member_device,
                "group_key": member_group,
                "description": parsed.get("description")
                or parsed.get("图片描述")
                or (photo.get("图片描述") if photo else "")
                or "",
                "selection_index": index,
            })
        return members

    @staticmethod
    def _choose_role_members(unique_members: list[dict[str, Any]]):
        by_role: dict[str, list[dict[str, Any]]] = {role: [] for role in ROLE_ORDER}
        for member in unique_members:
            role = member.get("role")
            if role in by_role:
                by_role[role].append(member)
        selected: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        for role in ROLE_ORDER:
            candidates = by_role[role]
            if not candidates:
                continue
            uploaded = [m for m in candidates if m["uploaded"]]
            chosen = uploaded[0] if uploaded else candidates[0]
            selected.append(chosen)
            for member in candidates:
                if member is chosen:
                    continue
                if role == "标识":
                    reason = "两张等效标识照均上传成功，至多一张进入本次图组"
                else:
                    reason = f"同角色（{role}）已有照片进入图组，该照片保留自己的记录作为未采用图组"
                excluded.append({
                    "photo_id": member["photo_id"],
                    "role": role,
                    "原因": reason,
                    "拍摄日": member.get("shot_date", ""),
                    "设备": member.get("device_id", ""),
                })
        return selected, excluded

    def _decide_status(
        self,
        *,
        mixed: bool,
        upload_failed: bool,
        date_mismatch: list[dict[str, Any]],
        missing_roles: list[str],
        selected_unuploaded: list[dict[str, Any]],
        observation_id: int,
        shoot_date: str,
        group_key: str,
        require_confirmation: bool = False,
    ) -> tuple[str, str, str]:
        if mixed:
            return "待核办", "两组混用，待核办", "提交照片包含两个图组/设备，不能混入同一次签收"
        if upload_failed:
            return "待核办", "上传失败，待核办", "图组照片上传失败，已指回原设备待办"
        if date_mismatch:
            pids = [m["photo_id"] for m in date_mismatch]
            return "待核办", "拍摄日不一致，待核办", f"照片 {pids} 与签收拍摄日 {shoot_date} 不同，不能组成同一签收"
        if missing_roles:
            return "待核办", "图组缺件，待核办", "缺少角色照片：" + "、".join(missing_roles)
        if selected_unuploaded:
            pids = [m["photo_id"] for m in selected_unuploaded]
            return "待核办", "照片未传完，待核办", f"进入图组的照片 {pids} 尚未传完，已登记设备待办"
        competitor = self._accepted_competitor(observation_id, shoot_date, group_key)
        if competitor is not None:
            return (
                "未采用",
                "同观测同日已有采用图组，本图组未采用",
                f"同一次复测已采用 {competitor.get('登记编号')}（{competitor.get('图组编号')}）",
            )
        if require_confirmation:
            return "待确认", "图组齐套，待确认", "三张角色照片齐套，确认签收后才能作为有效证据"
        return "已确认", "图组签收完成", "三张角色照片齐套且均已上传"

    def _find_submission(
        self,
        observation_id: int,
        group_key: str,
        device_id: str,
        shoot_date: str,
    ) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if (
                row.get("观测记录ID") == observation_id
                and str(row.get("图组编号")) == group_key
                and str(row.get("提交设备")) == device_id
                and str(row.get("拍摄日"))[:10] == str(shoot_date or "")[:10]
            ):
                return row
        return None

    def _accepted_competitor(
        self,
        observation_id: int,
        shoot_date: str,
        exclude_group: str,
    ) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if (
                row.get("观测记录ID") == observation_id
                and str(row.get("拍摄日"))[:10] == str(shoot_date or "")[:10]
                and row.get("status") == "已确认"
                and str(row.get("图组编号")) != exclude_group
            ):
                return row
        return None

    @staticmethod
    def _public_member(member: dict[str, Any]) -> dict[str, Any]:
        return {
            "photo_id": member["photo_id"],
            "role": member.get("role", ""),
            "shot_date": member.get("shot_date", ""),
            "upload_state": member.get("upload_state", "已上传"),
            "uploaded": bool(member.get("uploaded", True)),
            "device_id": member.get("device_id", ""),
            "group_key": member.get("group_key", ""),
            "description": member.get("description", ""),
        }

    def _sync_device_todos(
        self,
        db: Any,
        receipt: dict[str, Any],
        bankline: dict[str, Any],
        members: list[dict[str, Any]],
        *,
        operator: str,
    ) -> list[dict[str, Any]]:
        """为未传完/失败照片创建或复用设备待办，待办可指回签收单与观测。"""
        todo_rows = store.read(db, "device_todo")
        todos: list[dict[str, Any]] = []
        seen_pids: set[int] = set()
        for member in members:
            pid = as_int(member.get("photo_id"))
            if pid is None or pid in seen_pids:
                continue
            seen_pids.add(pid)
            device = str(member.get("device_id") or receipt.get("提交设备") or "未登记设备")
            state = str(member.get("upload_state") or "")
            is_failed = state in FAILED_STATES or bool(receipt.get("上传失败"))
            todo_type = "上传失败待重传" if is_failed else "照片未传完"
            observation_label = receipt.get("观测编号") or bankline.get("登记编号") or f"BANK-{receipt.get('观测记录ID')}"
            existing = next(
                (
                    row for row in todo_rows
                    if str(row.get("设备编号")) == device
                    and str(row.get("关联照片号")) == str(pid)
                    and str(row.get("观测编号")) == str(observation_label)
                    and row.get("status") in ("待上传", "待核办")
                ),
                None,
            )
            if existing is not None:
                existing["签收单编号"] = receipt.get("登记编号", "")
                existing["待办类型"] = todo_type
                existing["备注说明"] = f"岸线图组 {receipt.get('登记编号')} 的照片 {pid}：{todo_type}"
                todos.append({k: existing.get(k) for k in ("id", "登记编号", "设备编号", "关联照片号", "待办类型", "status")})
                continue
            todo_id = max((int(r.get("id", 0)) for r in todo_rows), default=0) + 1
            todo = {
                "id": todo_id,
                "status": "待上传",
                "pending": True,
                "abnormal": True,
                "设备编号": device,
                "关联照片号": str(pid),
                "待办类型": todo_type,
                "观测编号": str(observation_label),
                "签收单编号": receipt.get("登记编号", ""),
                "创建时间": now_text(),
                "登记编号": f"DTODO-{todo_id:04d}",
                "负责人": operator or device,
                "生效版本": "v1.0",
                "备注说明": f"岸线图组 {receipt.get('登记编号')} 照片 {pid} 需在原设备 {device} 补传",
            }
            todo_rows.append(todo)
            todos.append({k: todo.get(k) for k in ("id", "登记编号", "设备编号", "关联照片号", "待办类型", "status")})
        db.execute(
            "INSERT INTO modules(name, records) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET records=excluded.records",
            ("device_todo", json.dumps(todo_rows, ensure_ascii=False)),
        )
        return todos
