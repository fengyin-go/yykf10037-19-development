"""跨班交班测试：签发、补报、重复导入、接管、领取、补核与文件有效性。"""
from __future__ import annotations

import unittest

from app.services import handover as H
from app.store import store


class HandoverTestCase(unittest.TestCase):
    def setUp(self) -> None:
        store.reset()

    def _create_two_segment_package(self) -> dict:
        return H.create_package({
            "巡逻记录ID": [6],
            "班次": "2026-08-18 白班",
            "指定接班队伍": "福州通信抢修一队",
            "签发人": "值班员吴桐",
        })


class TestSignPackage(HandoverTestCase):
    def test_sign_from_patrol_keeps_shift_patrol_no_and_evidence(self):
        """签发交班包必须保留班次、原巡逻编号与现场复查证据。"""
        detail = self._create_two_segment_package()
        package = detail["package"]
        self.assertEqual(package["班次"], "2026-08-18 白班")
        self.assertEqual(package["原巡逻编号"], "P-HT-20260818-02")
        self.assertTrue(package["现场复查证据"])
        self.assertEqual(len(detail["tasks"]), 2)
        self.assertEqual(detail["files"][0]["文件版本"], 1)
        content, _ = H.export_content(package["id"])
        self.assertIn("# 班次：2026-08-18 白班", content)
        self.assertIn("# 原巡逻编号：P-HT-20260818-02", content)
        self.assertIn("# 现场复查证据：", content)
        self.assertIn("洪塘大桥北引道", content)
        self.assertIn("洪塘大桥南引道", content)

    def test_sign_requires_patrol_and_designated_team(self):
        with self.assertRaises(H.HandoverError):
            H.create_package({"班次": "夜班", "指定接班队伍": "某队", "签发人": "甲"})
        with self.assertRaises(H.HandoverError):
            H.create_package({"巡逻记录ID": [6], "班次": "夜班", "签发人": "甲"})

    def test_sign_unknown_patrol(self):
        with self.assertRaises(H.HandoverError) as ctx:
            H.create_package({
                "巡逻记录ID": [999], "班次": "夜班",
                "指定接班队伍": "某队", "签发人": "甲",
            })
        self.assertEqual(ctx.exception.status_code, 404)


class TestSupplementKeepsAttachment(HandoverTestCase):
    def test_supplement_one_segment_leaves_other_valid(self):
        """带两条路段的复查只补报一条，另一条仍可用于架设。"""
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        result = H.supplement({
            "package_id": package_id,
            "巡逻记录ID": 6,
            "路段": "洪塘大桥北引道",
            "复查结论": "北引道盲区已消除，无需架设",
            "复查证据": "2026-08-18 08:00 北引道复测截图",
        })
        tasks = {task["路段"]: task for task in result["package"]["tasks"]}
        self.assertEqual(tasks["洪塘大桥北引道"]["任务状态"], "待补核")
        self.assertFalse(tasks["洪塘大桥北引道"]["有效"])
        self.assertEqual(tasks["洪塘大桥南引道"]["任务状态"], "待架设")
        self.assertTrue(tasks["洪塘大桥南引道"]["有效"])

    def test_supplement_does_not_modify_sent_file(self):
        """补报不改动已经发送的附件，历史版本原样可查。"""
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        file_row = H.register_export(package_id, uploader="值班员吴桐")
        before = str(file_row["快照"])
        H.supplement({
            "package_id": package_id,
            "巡逻记录ID": 6,
            "路段": "洪塘大桥北引道",
            "复查结论": "北引道盲区已消除，无需架设",
            "复查证据": "2026-08-18 08:00 北引道复测截图",
        })
        after = H.file_row(file_row["id"])
        self.assertEqual(before, str(after["快照"]))
        content, _ = H.export_content(package_id, version=file_row["文件版本"])
        self.assertEqual(content, before)
        # 旧版本成为历史文件，值为当前版本以下的文件均失效
        listed = {row["文件名"]: row for row in H.list_files(package_id=package_id)}
        self.assertFalse(listed[file_row["文件名"]]["是否有效"])

    def test_supplement_multi_segment_requires_segment(self):
        detail = self._create_two_segment_package()
        with self.assertRaises(H.HandoverError):
            H.supplement({
                "package_id": detail["package"]["id"],
                "巡逻记录ID": 6,
                "复查结论": "全部消除",
                "复查证据": "复测记录",
            })


class TestRepeatImport(HandoverTestCase):
    def test_repeat_import_does_not_duplicate_tasks(self):
        """同一交班包重复导入不重复登记站点任务。"""
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        file_row = H.register_export(package_id)
        first = H.import_package({
            "package_id": package_id, "文件指纹": file_row["文件指纹"],
            "接班队伍": "福州通信抢修一队", "操作人": "抢修一队队长",
        })
        task_rows_before = len([row for row in store.rows("handover_task") if row["package_id"] == package_id])
        second = H.import_package({
            "package_id": package_id, "文件指纹": file_row["文件指纹"],
            "接班队伍": "福州通信抢修一队", "操作人": "抢修一队队长",
        })
        task_rows_after = len([row for row in store.rows("handover_task") if row["package_id"] == package_id])
        self.assertEqual(len(first["tasks"]), 2)
        self.assertEqual(len(second["tasks"]), 2)
        self.assertTrue(second["重复导入"])
        self.assertEqual(task_rows_before, task_rows_after)

    def test_stale_file_import_cannot_be_used_for_erection(self):
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        file_row = H.register_export(package_id)
        H.supplement({
            "package_id": package_id, "巡逻记录ID": 6, "路段": "洪塘大桥北引道",
            "复查结论": "北引道已消除", "复查证据": "复测记录",
        })
        result = H.import_package({
            "package_id": package_id, "文件指纹": file_row["文件指纹"],
            "接班队伍": "福州通信抢修一队",
        })
        self.assertFalse(result["文件有效"])
        self.assertEqual(result["待补核任务数"], 1)


class TestTakeoverAuthorization(HandoverTestCase):
    def test_only_designated_team_can_takeover(self):
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        with self.assertRaises(H.HandoverError) as ctx:
            H.takeover(package_id, team="其他救援队")
        self.assertEqual(ctx.exception.status_code, 403)
        result = H.takeover(package_id, team="福州通信抢修一队", operator="队长周宁")
        self.assertEqual(result["receipt"]["status"], "已接受")

    def test_unauthorized_view_only_sees_hazards(self):
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        file_row = detail["files"][0]
        limited = H.view_file(file_row["id"], viewer_team="无关队伍")
        self.assertTrue(limited["limited_view"])
        self.assertIn("已有隐患", limited)
        self.assertNotIn("指定接班队伍", limited)
        full = H.view_file(file_row["id"], viewer_team="福州通信抢修一队")
        self.assertFalse(full["limited_view"])

    def test_seeded_package_accepted_by_designated_team(self):
        """种子场景：上一班已打包原记录，接班人已接受交班。"""
        packages = H.list_packages()
        package = next(row for row in packages if row["交班单号"] == "HO-XDK-20260818-01")
        self.assertEqual(package["status"], "已接受")
        receipt = H.list_receipts(package_id=package["id"])[0]
        self.assertEqual(receipt["接班队伍"], "福州通信抢修二队")
        self.assertEqual(receipt["package_status"], "已接受")


class TestEquipmentAndErection(HandoverTestCase):
    def test_invalid_recheck_blocks_claim_and_erection(self):
        """文件里的失效复查不能继续用于领取器材或确认架设。"""
        with self.assertRaises(H.HandoverError):
            H.claim_action(1, "确认领取", team="福州通信抢修二队")
        with self.assertRaises(H.HandoverError):
            H.confirm_erection(1, team="福州通信抢修二队")

    def test_valid_task_can_claim_and_erect(self):
        H.claim_action(2, "确认领取", team="福州通信抢修二队", operator="周宁")
        result = H.confirm_erection(2, team="福州通信抢修二队", operator="周宁")
        self.assertEqual(result["task"]["任务状态"], "已架设")
        station = store.find("comm_tower", result["station"]["id"])
        self.assertEqual(station["站点位置"], "福州市西道口物流园北门")
        self.assertEqual(station["status"], "运行中")

    def test_erection_requires_claim(self):
        detail = self._create_two_segment_package()
        H.takeover(detail["package"]["id"], team="福州通信抢修一队")
        south = next(
            task for task in store.rows("handover_task")
            if task["package_id"] == detail["package"]["id"] and task["路段"] == "洪塘大桥南引道"
        )
        with self.assertRaises(H.HandoverError):
            H.confirm_erection(south["id"], team="福州通信抢修一队")

    def test_receipt_view_tells_whether_can_claim_and_how_to_return(self):
        """收到复查更正后，重开领取记录要说明能否领机、如何交回。"""
        receipt = H.list_receipts(package_id=1)[0]
        invalid_claim = next(claim for claim in receipt["领取记录"] if not claim["有效复查"])
        self.assertFalse(invalid_claim["可领取"])
        self.assertIn("不能领取", invalid_claim["领机说明"])
        self.assertIn("交回", invalid_claim["领机说明"])
        valid_claim = next(claim for claim in receipt["领取记录"] if claim["有效复查"])
        self.assertTrue(valid_claim["可领取"])
        self.assertIn("可确认领取", valid_claim["领机说明"])

    def test_return_task_after_recheck(self):
        H.claim_action(1, "交回任务", team="福州通信抢修二队")
        claim = store.find("equipment_claim", 1)
        self.assertEqual(claim["status"], "已交回")
        task = store.find("handover_task", 1)
        self.assertEqual(task["任务状态"], "已交回")


class TestTwoSegmentReexport(HandoverTestCase):
    def test_export_two_segments_supplement_one_reimport(self):
        """带两条路段的复查导出，补报一条后原包接管并重复上传。"""
        detail = self._create_two_segment_package()
        package_id = detail["package"]["id"]
        file_v1 = H.register_export(package_id, uploader="值班员吴桐")
        H.supplement({
            "package_id": package_id, "巡逻记录ID": 6, "路段": "洪塘大桥北引道",
            "复查结论": "北引道盲区已消除，无需架设",
            "复查证据": "2026-08-18 08:00 北引道复测截图",
        })
        first = H.import_package({
            "package_id": package_id, "文件指纹": file_v1["文件指纹"],
            "接班队伍": "福州通信抢修一队", "操作人": "抢修一队队长",
        })
        second = H.import_package({
            "package_id": package_id, "文件指纹": file_v1["文件指纹"],
            "接班队伍": "福州通信抢修一队", "操作人": "抢修一队队长",
        })
        self.assertEqual(len(second["tasks"]), 2)
        self.assertTrue(second["重复导入"])
        H.takeover(package_id, team="福州通信抢修一队", operator="抢修一队队长")

        north = next(task for task in store.rows("handover_task")
                     if task["package_id"] == package_id and "北" in task["路段"])
        H.recheck_task(north["id"], {
            "复查结论": "北引道盲区已消除", "复查证据": "2026-08-18 08:05 复测",
            "架设必要": False,
        })
        latest = H.register_export(package_id, uploader="当班")
        self.assertGreater(latest["文件版本"], file_v1["文件版本"])
        self.assertTrue(latest["是否有效"])

        south = next(task for task in store.rows("handover_task")
                     if task["package_id"] == package_id and "南" in task["路段"])
        claim = next(row for row in store.rows("equipment_claim")
                     if row["task_id"] == south["id"] and row["status"] == "待领取")
        H.claim_action(claim["id"], "确认领取", team="福州通信抢修一队")
        H.confirm_erection(south["id"], team="福州通信抢修一队")

        tasks = {task["路段"]: task for task in H.list_tasks(package_id=package_id)}
        self.assertEqual(tasks["洪塘大桥南引道"]["任务状态"], "已架设")
        self.assertEqual(tasks["洪塘大桥北引道"]["任务状态"], "无需架设")
        files = {row["文件名"]: row for row in H.list_files(package_id=package_id)}
        self.assertFalse(files[file_v1["文件名"]]["是否有效"])
        self.assertTrue(files[latest["文件名"]]["是否有效"])
        # 种子场景 1 条 + 本次补报 1 条，只动了北引道
        self.assertEqual(len(store.rows("handover_supplement")), 2)
        self.assertEqual(
            sum(1 for row in store.rows("handover_supplement")
                if row["package_id"] == package_id),
            1,
        )


if __name__ == "__main__":
    unittest.main()
