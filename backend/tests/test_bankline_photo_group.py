"""岸线图组签收单业务测试。

覆盖需求中的完整链路：
- 同记录同拍摄日才能组签，同一照片号不重复计数、不三用；
- 相册重复进入去重、两张等效桩牌至多一张入组、第二张实地照片留档；
- 未传完/上传失败指回设备待办，完整确认前不算完成；
- 两队两图组先后提交：首组采用、次组未采用可回查；
- 回条迟到/重传幂等；登记岸线实际新增三条关联并确认观测；
- 混入第二组或上传失败时留下待核办件且禁止办结。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store import store  # noqa: E402
from app.services.bankline import BanklineService  # noqa: E402
from app.services.photo import PhotoService  # noqa: E402
from app.services.bankline_photo_group import BanklinePhotoGroupService  # noqa: E402


class BanklinePhotoGroupTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_path = tempfile.mktemp(suffix="_bpg.sqlite3")
        Path(self.db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = self.db_path
        import app.store as sm

        sm.store.path = Path(self.db_path)
        sm.store.__init__()
        self.groups = BanklinePhotoGroupService()
        self.bankline = BanklineService()
        self.photos = PhotoService()
        self._photo_seq = 0
        self._bank_seq = 0

    def tearDown(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            Path(self.db_path + suffix).unlink(missing_ok=True)

    def make_bankline(self, date: str = "2026-12-01", spot: str = "龙子湖冲刷边缘") -> dict:
        self._bank_seq += 1
        entry, missing = self.bankline.create_entry({
            "观测点位": spot,
            "变化类型": "冲刷",
            "变化幅度": "0.6m",
            "记录日期": date,
            "登记编号": f"BANK-T{self._bank_seq:03d}",
            "负责人": "巡护员甲",
        })
        self.assertIsNotNone(entry, f"岸线记录创建失败：{missing}")
        return entry

    def make_photo(self, desc: str, date: str = "2026-12-01", position: str = "龙子湖冲刷边缘") -> int:
        self._photo_seq += 1
        entry, missing = self.photos.create_entry({
            "拍摄位置": position,
            "拍摄时间": date,
            "图片描述": desc,
            "分类标签": "岸线变化",
            "登记编号": f"PHOT-T{self._photo_seq:03d}",
            "负责人": "巡护员甲",
        })
        self.assertIsNotNone(entry, f"照片创建失败：{missing}")
        return int(entry["id"])

    def three_roles(self, pano: int, near: int, marker: int, **overrides) -> list[dict]:
        items = [
            {"photo_id": pano, "role": "全景"},
            {"photo_id": near, "role": "近景"},
            {"photo_id": marker, "role": "标识"},
        ]
        if overrides:
            for item in items:
                item.update(overrides)
        return items

    def register(self, bankline_id: int):
        return self.bankline.run_action(bankline_id, "登记岸线")


class TestPhotoGroupHappyPath(BanklinePhotoGroupTestBase):
    def test_01_complete_group_confirms_and_registration_adds_three_links(self):
        """完整三角色图组确认后，登记岸线实际新增三条影像关联并确认观测。"""
        bankline = self.make_bankline()
        bid = int(bankline["id"])
        pano = self.make_photo("冲刷边缘全景")
        near = self.make_photo("护坡近景")
        marker = self.make_photo("清晰桩牌")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "TEAM-A-G1",
            "device_id": "PHONE-A",
            "selections": self.three_roles(pano, near, marker),
        })
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(result["accepted"], result["message"])
        receipt = result["entry"]
        self.assertEqual(receipt["status"], "已确认")
        self.assertEqual(result["selected_photo_ids"], [pano, near, marker])
        self.assertFalse(receipt["pending"])

        entry, message = self.register(bid)
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已确认")
        self.assertEqual(entry["本次新增影像关联"], 3)
        self.assertEqual(entry["绑定照片号"], [pano, near, marker])

        refs = store.get_refs_to("bankline", bid, "photo_of_bankline")
        self.assertEqual(len(refs), 3)
        self.assertEqual({r["source_id"] for r in refs}, {pano, near, marker})
        bound = store.get_bankline_photos(bid)
        self.assertEqual({p["id"] for p in bound}, {pano, near, marker})

    def test_02_same_photo_cannot_count_as_three_roles(self):
        """同一张照片同时充当全景/近景/标识时只计一个照片号，缺两角色不能办结。"""
        bid = int(self.make_bankline()["id"])
        only = self.make_photo("唯一一张照片")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-DUP-ROLE",
            "device_id": "PHONE-A",
            "selections": [
                {"photo_id": only, "role": "全景"},
                {"photo_id": only, "role": "近景"},
                {"photo_id": only, "role": "标识"},
            ],
        })
        receipt = result["entry"]
        self.assertEqual(receipt["status"], "待核办")
        self.assertEqual(result["deduped_photo_ids"], [only])
        self.assertIn("近景", receipt["缺失角色"])
        self.assertIn("标识", receipt["缺失角色"])
        self.assertEqual(receipt["选中照片号"], [only])

        entry, message = self.register(bid)
        self.assertIsNone(entry)
        self.assertIn("不能办结", message)
        self.assertEqual(store.get_refs_to("bankline", bid, "photo_of_bankline"), [])

    def test_03_near_photo_reentered_twice_is_one_photo_number(self):
        """护坡近照从相册再进入两回，签收中仍只对应一个照片号。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("全景")
        near = self.make_photo("护坡近照")
        marker = self.make_photo("桩牌")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-REENTER",
            "device_id": "PHONE-A",
            "selections": [
                {"photo_id": pano, "role": "全景"},
                {"photo_id": near, "role": "近景"},
                {"photo_id": near, "role": "近景"},  # 相册重复进入
                {"photo_id": marker, "role": "标识"},
            ],
        })
        self.assertTrue(result["accepted"], result["message"])
        self.assertEqual(result["selected_photo_ids"], [pano, near, marker])
        self.assertEqual(result["deduped_photo_ids"], [near])

        entry, _ = self.register(bid)
        self.assertIsNotNone(entry)
        refs = store.get_refs_to("bankline", bid, "photo_of_bankline")
        self.assertEqual({r["source_id"] for r in refs}, {pano, near, marker})


class TestPhotoGroupRoleRules(BanklinePhotoGroupTestBase):
    def test_04_two_equivalent_marker_photos_only_one_enters(self):
        """两队的等效桩牌照都上传成功后，至多一张进入本次图组，另一张留档。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("护坡全景")
        near = self.make_photo("护坡近景")
        marker_team1 = self.make_photo("第一队重传的桩牌照")
        marker_team2 = self.make_photo("第二队拍到的清楚桩牌")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-TWO-MARKER",
            "device_id": "PHONE-A",
            "selections": [
                {"photo_id": pano, "role": "全景"},
                {"photo_id": near, "role": "近景"},
                {"photo_id": marker_team1, "role": "标识"},
                {"photo_id": marker_team2, "role": "标识"},
            ],
        })
        receipt = result["entry"]
        self.assertEqual(receipt["status"], "已确认")
        self.assertEqual(receipt["选中照片号"][2], marker_team1)
        excluded_ids = [e["photo_id"] for e in receipt["排除照片"]]
        self.assertIn(marker_team2, excluded_ids)
        self.assertTrue(any("至多一张" in e["原因"] for e in receipt["排除照片"]))
        # 未采用的第二张标识照仍保留自己的照片记录。
        self.assertIsNotNone(store.find("photo", marker_team2))

        entry, _ = self.register(bid)
        self.assertIsNotNone(entry)
        refs = store.get_refs_to("bankline", bid, "photo_of_bankline")
        self.assertEqual({r["source_id"] for r in refs}, {pano, near, marker_team1})

    def test_05_second_distinct_field_photo_keeps_own_record(self):
        """第二张实地拍摄的近景照片不与第一张合并，保留独立记录与回查入口。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("全景")
        near_first = self.make_photo("第一张护坡近照")
        near_second = self.make_photo("第二张实地护坡近照")
        marker = self.make_photo("桩牌")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-TWO-NEAR",
            "device_id": "PHONE-A",
            "selections": [
                {"photo_id": pano, "role": "全景"},
                {"photo_id": near_first, "role": "近景"},
                {"photo_id": near_second, "role": "近景"},
                {"photo_id": marker, "role": "标识"},
            ],
        })
        self.assertTrue(result["accepted"])
        self.assertEqual(result["selected_photo_ids"][1], near_first)
        self.assertIn(near_second, result["excluded_photo_ids"])
        self.assertIsNotNone(store.find("photo", near_second))
        # 未采用图组可按观测回查。
        unused = self.groups.unused_groups(bid)
        self.assertTrue(any(
            any(p["photo_id"] == near_second for p in r.get("全部照片", []))
            for r in unused
        ))


class TestUploadAndDeviceTodo(BanklinePhotoGroupTestBase):
    def test_06_unfinished_photos_point_back_to_device_todo(self):
        """没传完的照片生成指回原设备的待办，完整确认前不能办结。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("全景")
        near = self.make_photo("近景")
        marker = self.make_photo("桩牌")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-UPLOADING",
            "device_id": "PHONE-B",
            "selections": [
                {"photo_id": pano, "role": "全景", "upload_state": "已上传"},
                {"photo_id": near, "role": "近景", "upload_state": "上传中"},
                {"photo_id": marker, "role": "标识", "upload_state": "未上传"},
            ],
        })
        receipt = result["entry"]
        self.assertEqual(receipt["status"], "待核办")
        self.assertTrue(receipt["pending"])
        todos = self.groups.device_todos("PHONE-B")
        todo_pids = {int(t["关联照片号"]) for t in todos}
        self.assertIn(near, todo_pids)
        self.assertIn(marker, todo_pids)
        self.assertTrue(all(t["设备编号"] == "PHONE-B" for t in todos))

        entry, message = self.register(bid)
        self.assertIsNone(entry)
        self.assertIn("不能办结", message)
        self.assertEqual(store.get_refs_to("bankline", bid, "photo_of_bankline"), [])

        # 补传完成后可确认并登记。
        for pid, state in ((near, "已上传"), (marker, "已上传")):
            row, msg = self.groups.update_upload(result["receipt_id"], pid, state)
            self.assertIsNotNone(row, msg)
        confirmed, msg = self.groups.run_action(result["receipt_id"], "确认签收")
        self.assertIsNotNone(confirmed, msg)
        self.assertEqual(confirmed["status"], "已确认")
        entry, _ = self.register(bid)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["本次新增影像关联"], 3)

    def test_07_upload_failure_leaves_review_item(self):
        """上传失败留下待核办件和设备待办。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("全景")
        near = self.make_photo("近景")
        marker = self.make_photo("桩牌")
        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-FAILED",
            "device_id": "PHONE-C",
            "upload_failed": True,
            "selections": self.three_roles(pano, near, marker),
        })
        receipt = result["entry"]
        self.assertEqual(receipt["status"], "待核办")
        self.assertTrue(receipt["abnormal"])
        self.assertEqual(len(self.groups.pending_reviews()), 1)
        todo_types = {t["待办类型"] for t in self.groups.device_todos("PHONE-C")}
        self.assertIn("上传失败待重传", todo_types)
        entry, _ = self.register(bid)
        self.assertIsNone(entry)


class TestTwoPhonesAndLateReceipt(BanklinePhotoGroupTestBase):
    def test_08_two_groups_sequential_first_adopted_second_unused(self):
        """两部手机先后送完整图组：首组采用，次组记未采用并可回查；登记只加三条。"""
        bid = int(self.make_bankline()["id"])
        a1 = self.make_photo("一队全景")
        a2 = self.make_photo("一队近景")
        a3 = self.make_photo("一队桩牌（重传）")
        b1 = self.make_photo("二队全景")
        b2 = self.make_photo("二队近景")
        b3 = self.make_photo("二队清楚桩牌")

        first = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "PHONE-A-GROUP",
            "device_id": "PHONE-A",
            "ack_delayed": True,  # 首份回执压住、迟到
            "selections": self.three_roles(a1, a2, a3),
        })
        self.assertEqual(first["entry"]["回执状态"], "回执未达")
        self.assertEqual(first["entry"]["status"], "已确认")

        second = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "PHONE-B-GROUP",
            "device_id": "PHONE-B",
            "selections": self.three_roles(b1, b2, b3),
        })
        self.assertEqual(second["entry"]["status"], "未采用")
        self.assertTrue(second["entry"]["未采用图组"])

        unused = self.groups.unused_groups(bid)
        self.assertIn(second["receipt_id"], [r["id"] for r in unused])
        unused_row = store.find("bankline_photo_group", second["receipt_id"])
        self.assertEqual(
            {m["photo_id"] for m in unused_row["全部照片"]}, {b1, b2, b3}
        )

        # 压住首份回执的情况下，从岸线列表打开原观测办理登记。
        entry, message = self.register(bid)
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已确认")
        self.assertEqual(entry["本次新增影像关联"], 3)
        refs = store.get_refs_to("bankline", bid, "photo_of_bankline")
        self.assertEqual({r["source_id"] for r in refs}, {a1, a2, a3})

    def test_09_late_receipt_retransmission_is_idempotent(self):
        """已到后台但回条迟到时重传同一图组，不重复建单。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("全景")
        near = self.make_photo("近景")
        marker = self.make_photo("桩牌")
        payload = {
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-LATE-ACK",
            "device_id": "PHONE-A",
            "selections": self.three_roles(pano, near, marker),
        }
        first = self.groups.submit_group(dict(payload, ack_delayed=True))
        second = self.groups.submit_group(payload)  # 客户端没收到回条，重传

        self.assertTrue(second["duplicate"])
        self.assertEqual(second["receipt_id"], first["receipt_id"])
        rows = store.rows("bankline_photo_group")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["回执状态"], "已回执（迟到）")

        # 重传桩牌照的单张状态回传也不产生新签收单。
        row, msg = self.groups.update_upload(first["receipt_id"], marker, "已上传")
        self.assertIsNotNone(row, msg)
        self.assertEqual(len(store.rows("bankline_photo_group")), 1)

    def test_10_mixed_second_group_blocks_close_and_is_queryable(self):
        """一个签收里混入第二组照片：待核办、禁止办结，未采用图组可回查。"""
        bid = int(self.make_bankline()["id"])
        pano = self.make_photo("本组全景")
        near = self.make_photo("本组近景")
        marker = self.make_photo("混入组桩牌")

        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-MAIN",
            "device_id": "PHONE-A",
            "selections": [
                {"photo_id": pano, "role": "全景", "group_key": "G-MAIN"},
                {"photo_id": near, "role": "近景", "group_key": "G-MAIN"},
                {"photo_id": marker, "role": "标识", "group_key": "G-SECOND"},
            ],
        })
        receipt = result["entry"]
        self.assertEqual(receipt["status"], "待核办")
        self.assertIn("G-SECOND", receipt["混用图组"])
        self.assertTrue(self.groups.unused_groups(bid))

        entry, message = self.register(bid)
        self.assertIsNone(entry)
        self.assertIn("不能办结", message)
        self.assertEqual(store.get_refs_to("bankline", bid, "photo_of_bankline"), [])

    def test_11_existing_manual_binding_plus_registration_adds_three(self):
        """巡护员先办理原有影像绑定，再登记岸线：图组三张为实际新增关联。"""
        bid = int(self.make_bankline()["id"])
        old_photo = self.make_photo("此前手工绑定的影像")
        self.assertTrue(self.photos.link_to_bankline(old_photo, bid))

        pano = self.make_photo("图组全景")
        near = self.make_photo("图组近景")
        marker = self.make_photo("图组桩牌")
        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-AFTER-MANUAL",
            "device_id": "PHONE-A",
            "selections": self.three_roles(pano, near, marker),
        })
        self.assertTrue(result["accepted"])

        entry, message = self.register(bid)
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["本次新增影像关联"], 3)
        refs = store.get_refs_to("bankline", bid, "photo_of_bankline")
        self.assertEqual(len(refs), 4)
        self.assertEqual(
            {r["source_id"] for r in refs}, {old_photo, pano, near, marker}
        )

    def test_12_confirmation_gate_before_completion(self):
        """要求确认时，齐套临时结果仍是待确认；确认后登记才放行。"""
        bid = int(self.make_bankline()["id"])
        ids = [self.make_photo(d) for d in ("全景", "近景", "桩牌")]
        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-GATE",
            "device_id": "PHONE-A",
            "require_confirmation": True,
            "selections": self.three_roles(*ids),
        })
        self.assertEqual(result["entry"]["status"], "待确认")
        self.assertTrue(result["entry"]["pending"])
        entry, _ = self.register(bid)
        self.assertIsNone(entry)

        confirmed, message = self.groups.run_action(result["receipt_id"], "确认签收")
        self.assertIsNotNone(confirmed, message)
        self.assertEqual(confirmed["status"], "已确认")
        entry, _ = self.register(bid)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["本次新增影像关联"], 3)

    def test_13_wrong_shoot_date_cannot_form_receipt(self):
        """不同拍摄日的照片不能组成同一张签收。"""
        bid = int(self.make_bankline(date="2026-12-01")["id"])
        pano = self.make_photo("全景", date="2026-12-01")
        near = self.make_photo("近景", date="2026-12-02")
        marker = self.make_photo("桩牌", date="2026-12-01")
        result = self.groups.submit_group({
            "observation_id": bid,
            "shoot_date": "2026-12-01",
            "group_key": "G-DATE-MIX",
            "device_id": "PHONE-A",
            "selections": self.three_roles(pano, near, marker),
        })
        self.assertEqual(result["entry"]["status"], "待核办")
        self.assertIn(near, result["entry"]["日期不一致照片"])
        entry, _ = self.register(bid)
        self.assertIsNone(entry)


if __name__ == "__main__":
    unittest.main()
