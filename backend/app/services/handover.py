"""跨班交班领域服务：巡逻签发交班包、通信保障导入接管、领取设备与确认架设。

核心约束：
- 交班文件是签发时的不可变快照；补报只更新巡逻记录与任务，不修改已发附件。
- 同一交班包、同一指纹重复导入只复用已有接管与站点任务，不重复登记。
- 复查更正后，旧文件里的复查结论失效；相关任务转为“待补核”，不能用于确认架设。
- 只有交班单指定的接班队伍可以确认接管；其他队伍打开文件只能看到已有隐患。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Iterable

from app.store import store

PACKAGE_STATUS = ("已签发", "已接受", "已交回", "已完成")
TASK_STATUS = ("待架设", "待补核", "已架设", "无需架设", "已交回")
CLAIM_STATUS = ("待领取", "已领取", "已交回")


class HandoverError(Exception):
    """业务校验失败；路由层转换为 4xx。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _rows(table: str) -> list[dict[str, Any]]:
    return store.rows(table)


def _next_id(table: str) -> int:
    return max((int(row.get("id", 0)) for row in _rows(table)), default=0) + 1


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _find_by(table: str, **fields: Any) -> dict[str, Any] | None:
    for row in _rows(table):
        if all(row.get(key) == value for key, value in fields.items()):
            return row
    return None


def _patrol_no(patrol: dict[str, Any]) -> str:
    return str(patrol.get("巡逻编号") or f"P-{str(patrol.get('巡逻时间', '')).replace('-', '').replace(':', '').replace(' ', '-')}")


def _snapshot(package: dict[str, Any], tasks: Iterable[dict[str, Any]], version: int) -> str:
    """交班文件快照正文；指纹只由业务快照决定，保证同一版本可被识别。"""
    payload = {
        "交班单号": package.get("交班单号"),
        "班次": package.get("班次"),
        "原巡逻编号": package.get("原巡逻编号"),
        "现场复查证据": package.get("现场复查证据"),
        "指定接班队伍": package.get("指定接班队伍"),
        "文件版本": version,
        "站点任务": [
            {
                "原巡逻编号": task.get("原巡逻编号"),
                "路段": task.get("路段"),
                "站点位置": task.get("站点位置"),
                "覆盖范围": task.get("覆盖范围"),
                "设备类型": task.get("设备类型"),
                "复查结论": task.get("复查结论"),
                "复查证据": task.get("复查证据", ""),
                "任务状态": task.get("任务状态"),
                "有效": bool(task.get("有效")),
            }
            for task in tasks
        ],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint_for(package: dict[str, Any], tasks: Iterable[dict[str, Any]], version: int) -> str:
    return hashlib.sha1(_snapshot(package, tasks, version).encode("utf-8")).hexdigest()[:16].upper()


def _task_for_segment(patrol: dict[str, Any], segment: dict[str, Any]) -> dict[str, Any]:
    return {
        "路段": segment.get("路段") or patrol.get("巡逻区域", ""),
        "站点位置": segment.get("站点位置") or segment.get("路段") or patrol.get("巡逻区域", ""),
        "覆盖范围": segment.get("覆盖范围") or patrol.get("覆盖范围", ""),
        "设备类型": segment.get("设备类型") or "应急通信车4G基站",
        "复查结论": segment.get("复查结论") or patrol.get("巡逻结论", ""),
        "复查证据": segment.get("复查证据") or patrol.get("复查证据", ""),
        "架设必要": segment.get("架设必要", True),
    }


def _patrol_segments(patrol: dict[str, Any]) -> list[dict[str, Any]]:
    segments = patrol.get("交班站点")
    if isinstance(segments, list) and segments:
        return [_task_for_segment(patrol, item) for item in segments if isinstance(item, dict)]
    return [_task_for_segment(patrol, {"路段": patrol.get("巡逻区域", "")})]


def _package_tasks(package_id: int) -> list[dict[str, Any]]:
    return [row for row in _rows("handover_task") if row.get("package_id") == package_id]


def _package_files(package_id: int) -> list[dict[str, Any]]:
    return [row for row in _rows("handover_file") if row.get("package_id") == package_id]


def _package_receipts(package_id: int) -> list[dict[str, Any]]:
    return [row for row in _rows("handover_receipt") if row.get("package_id") == package_id]


def _task_claims(task_id: int) -> list[dict[str, Any]]:
    return [row for row in _rows("equipment_claim") if row.get("task_id") == task_id]


def _package(package_id: int) -> dict[str, Any]:
    package = store.find("handover_package", package_id)
    if package is None:
        raise HandoverError(f"交班包 {package_id} 不存在", 404)
    return package


def _current_patrol_version(patrol_id: int) -> int:
    patrol = store.find("patrol", patrol_id)
    if patrol is None:
        return 0
    return int(patrol.get("复查版本", 1) or 1)


def _file_view_limited(package: dict[str, Any], viewer_team: str | None, authorized: bool) -> bool:
    if authorized:
        return False
    return (viewer_team or "").strip() != str(package.get("指定接班队伍", "")).strip()


def _hazard_view(package: dict[str, Any], file: dict[str, Any]) -> dict[str, Any]:
    """未授权视图：只展示已有隐患，不展示复查证据、接班队伍和站点细节。"""
    patrol_ids = [int(item) for item in package.get("巡逻记录ID", [])]
    hazards = []
    for patrol_id in patrol_ids:
        patrol = store.find("patrol", patrol_id)
        if patrol:
            hazards.append({
                "巡逻编号": _patrol_no(patrol),
                "巡逻区域": patrol.get("巡逻区域", ""),
                "发现隐患": patrol.get("发现隐患", ""),
                "处置措施": patrol.get("处置措施", ""),
            })
    return {
        "文件": file.get("文件名"),
        "交班单号": package.get("交班单号"),
        "limited_view": True,
        "提示": "未由指定接班队伍打开，仅可查看已有隐患。",
        "已有隐患": hazards,
    }


def list_packages(
    *, status: str | None = None, keyword: str | None = None
) -> list[dict[str, Any]]:
    rows = list(_rows("handover_package"))
    if status:
        rows = [row for row in rows if row.get("status") == status]
    if keyword:
        needle = keyword.casefold()
        rows = [
            row for row in rows
            if needle in str(row.get("交班单号", "")).casefold()
            or needle in str(row.get("班次", "")).casefold()
            or needle in str(row.get("巡逻区域", "")).casefold()
        ]
    result = []
    for row in rows:
        tasks = _package_tasks(int(row["id"]))
        item = dict(row)
        item["任务数"] = len(tasks)
        item["待补核任务数"] = sum(1 for task in tasks if task.get("任务状态") == "待补核")
        item["有效待架设任务数"] = sum(
            1 for task in tasks
            if task.get("任务状态") == "待架设" and task.get("有效")
        )
        item["已架设任务数"] = sum(1 for task in tasks if task.get("任务状态") == "已架设")
        item["文件版本数"] = len(_package_files(int(row["id"])))
        result.append(item)
    return result


def get_package(package_id: int) -> dict[str, Any]:
    package = _package(package_id)
    tasks = [dict(task) for task in _package_tasks(package_id)]
    for task in tasks:
        task["可确认架设"] = bool(task.get("有效")) and task.get("任务状态") == "待架设"
    receipts = []
    for receipt in _package_receipts(package_id):
        item = dict(receipt)
        item["领取记录"] = [
            dict(claim) for claim in _rows("equipment_claim")
            if claim.get("receipt_id") == receipt.get("id")
        ]
        receipts.append(item)
    return {
        "package": dict(package),
        "tasks": tasks,
        "receipts": receipts,
        "files": [
            {**dict(row),
             "是否有效": file_effective(row),
             "status": "有效" if file_effective(row) else "已失效",
             "abnormal": not file_effective(row)}
            for row in _package_files(package_id)
        ],
        "supplements": [
            dict(row) for row in _rows("handover_supplement")
            if row.get("package_id") == package_id
        ],
    }


def create_package(values: dict[str, Any]) -> dict[str, Any]:
    """从巡逻发现签发跨班交班单，并生成第 1 版交班文件快照。"""
    patrol_ids_raw = values.get("巡逻记录ID") or values.get("原巡逻编号") or []
    if isinstance(patrol_ids_raw, (int, str)):
        patrol_ids_raw = [patrol_ids_raw]
    patrols: list[dict[str, Any]] = []
    for item in patrol_ids_raw:
        patrol = None
        if isinstance(item, int) or str(item).isdigit():
            patrol = store.find("patrol", int(item))
        if patrol is None:
            patrol = _find_by("patrol", 巡逻编号=str(item))
        if patrol is None:
            raise HandoverError(f"巡逻记录 {item} 不存在，无法签发交班单", 404)
        if patrol not in patrols:
            patrols.append(patrol)
    if not patrols:
        raise HandoverError("至少选择一条巡逻记录才能签发交班单")
    for field in ("班次", "指定接班队伍", "签发人"):
        if not str(values.get(field) or "").strip():
            raise HandoverError(f"缺少必填字段：{field}")

    package_id = _next_id("handover_package")
    patrol_nos = "、".join(_patrol_no(patrol) for patrol in patrols)
    evidence = str(values.get("现场复查证据") or "").strip()
    if not evidence:
        evidence = "；".join(
            f"{_patrol_no(patrol)} {patrol.get('巡逻区域', '')}复查：{patrol.get('巡逻结论', '')}"
            for patrol in patrols
        )
    package = {
        "id": package_id,
        "status": "已签发",
        "pending": True,
        "abnormal": False,
        "交班单号": values.get("交班单号") or f"HO-{datetime.now().strftime('%Y%m%d')}-{package_id:02d}",
        "班次": values["班次"],
        "巡逻区域": "、".join(dict.fromkeys(str(patrol.get("巡逻区域", "")) for patrol in patrols)),
        "原巡逻编号": patrol_nos,
        "巡逻记录ID": [int(patrol["id"]) for patrol in patrols],
        "现场复查证据": evidence,
        "指定接班队伍": values["指定接班队伍"],
        "签发人": values["签发人"],
        "签发时间": _now(),
        "当前记录版本": max(_current_patrol_version(int(patrol["id"])) for patrol in patrols),
        "备注说明": values.get("备注说明", ""),
    }
    _rows("handover_package").append(package)

    task_rows: list[dict[str, Any]] = []
    for patrol in patrols:
        for segment in _patrol_segments(patrol):
            task = {
                "id": _next_id("handover_task"),
                "status": "待架设" if segment["架设必要"] else "已架设",
                "pending": bool(segment["架设必要"]),
                "abnormal": False,
                "package_id": package_id,
                "交班单号": package["交班单号"],
                "巡逻记录ID": int(patrol["id"]),
                "原巡逻编号": _patrol_no(patrol),
                "路段": segment["路段"],
                "站点位置": segment["站点位置"],
                "覆盖范围": segment["覆盖范围"],
                "设备类型": segment["设备类型"],
                "复查结论": segment["复查结论"],
                "复查证据": segment.get("复查证据", ""),
                "来源复查版本": _current_patrol_version(int(patrol["id"])),
                "任务状态": "待架设" if segment["架设必要"] else "已架设",
                "有效": True,
                "架设时间": "",
                "备注说明": "",
            }
            _rows("handover_task").append(task)
            task_rows.append(task)

    file_row = _register_file(
        package, version=1,
        file_name=f"{package['交班单号']}_v1.csv",
        uploader=str(values.get("签发人") or ""),
        source="签发导出",
        note="签发时生成的交班文件快照",
    )
    package["文件指纹"] = file_row["文件指纹"]
    return get_package(package_id)


def _register_file(
    package: dict[str, Any],
    *,
    version: int,
    file_name: str,
    uploader: str,
    source: str,
    note: str,
    fingerprint: str | None = None,
    valid: bool | None = None,
) -> dict[str, Any]:
    tasks = _package_tasks(int(package["id"]))
    content = _snapshot(package, tasks, version)
    fingerprint = fingerprint or fingerprint_for(package, tasks, version)
    existing = next(
        (row for row in _package_files(int(package["id"]))
         if str(row.get("文件指纹", "")).upper() == fingerprint.upper()),
        None,
    )
    if existing is not None:
        return existing
    max_version = max(
        (int(row.get("文件版本", 1)) for row in _package_files(int(package["id"]))),
        default=0,
    )
    current = int(package.get("当前记录版本", 1) or 1)
    if valid is None:
        valid = version >= current
    row = {
        "id": _next_id("handover_file"),
        "status": "有效" if valid else "已失效",
        "pending": False,
        "abnormal": not valid,
        "package_id": int(package["id"]),
        "交班单号": package.get("交班单号"),
        "文件名": file_name,
        "文件版本": version,
        "文件指纹": fingerprint,
        "来源": source,
        "上传人": uploader,
        "上传时间": _now(),
        "是否有效": bool(valid),
        "说明": note,
        "快照": content,
        "最大文件版本": max(max_version, version),
    }
    _rows("handover_file").append(row)
    return row


def supplement(values: dict[str, Any]) -> dict[str, Any]:
    """补报复查更正：更新巡逻记录与任务状态，但不改动任何已发送附件。"""
    package = _package(int(values.get("package_id") or values.get("交班包ID") or 0))
    patrol_id = values.get("巡逻记录ID")
    patrol = store.find("patrol", int(patrol_id)) if patrol_id is not None else None
    if patrol is None:
        patrol_no = values.get("原巡逻编号")
        patrol = _find_by("patrol", 巡逻编号=str(patrol_no)) if patrol_no else None
    if patrol is None:
        raise HandoverError("补报必须指明原巡逻记录", 404)
    conclusion = str(values.get("复查结论") or "").strip()
    if not conclusion:
        raise HandoverError("补报必须填写复查结论")
    evidence = str(values.get("复查证据") or "").strip()
    segment = str(values.get("路段") or "").strip()

    old_conclusion = str(patrol.get("巡逻结论", ""))
    old_version = _current_patrol_version(int(patrol["id"]))
    new_version = old_version + 1
    patrol["原复查结论"] = old_conclusion
    patrol["巡逻结论"] = conclusion
    patrol["复查状态"] = "待补核"
    patrol["status"] = "待签认"
    patrol["pending"] = True
    patrol["abnormal"] = True
    patrol["复查版本"] = new_version
    patrol["更正时间"] = _now()
    patrol["更正说明"] = values.get("备注说明") or "复查更正"
    if evidence:
        patrol["复查证据"] = evidence
    patrol["备注说明"] = (
        f"{patrol.get('备注说明', '')}；{_now()} 复查更正：{conclusion}"
    ).strip("；")

    task_rows = [
        task for task in _package_tasks(int(package["id"]))
        if int(task.get("巡逻记录ID", 0)) == int(patrol["id"])
    ]
    if segment:
        task_rows = [task for task in task_rows if task.get("路段") == segment]
        if not task_rows:
            raise HandoverError(f"交班包内没有路段「{segment}」对应任务", 404)
    elif len(task_rows) > 1:
        raise HandoverError("该巡逻记录包含多个路段，请指定补报路段，避免影响其他有效任务")
    for task in task_rows:
        task["任务状态"] = "待补核"
        task["status"] = "待补核"
        task["有效"] = False
        task["abnormal"] = True
        task["pending"] = True
        task["失效原因"] = f"{_now()} 复查更正为第 {new_version} 版：{conclusion}"
        task["来源复查版本"] = old_version

    package["当前记录版本"] = max(int(package.get("当前记录版本", 1) or 1), new_version)
    package["pending"] = True
    package["abnormal"] = True

    supplement_row = {
        "id": _next_id("handover_supplement"),
        "status": "已补报",
        "pending": False,
        "abnormal": False,
        "package_id": int(package["id"]),
        "交班单号": package.get("交班单号"),
        "巡逻记录ID": int(patrol["id"]),
        "原巡逻编号": _patrol_no(patrol),
        "路段": segment or "全部路段",
        "原复查结论": old_conclusion,
        "复查结论": conclusion,
        "复查证据": evidence,
        "补报人": values.get("补报人") or values.get("操作人") or "",
        "补报时间": _now(),
        "说明": "补报只更新巡逻记录与任务，不修改已经发送的附件",
    }
    _rows("handover_supplement").append(supplement_row)
    return {
        "package": get_package(int(package["id"])),
        "supplement": supplement_row,
        "message": "复查更正已补报；已发送的旧附件保持不变，相关任务转为待补核",
    }


def _parse_content(content: str) -> dict[str, Any]:
    """解析导出文件中的元数据行，兼容签发导出的 CSV。"""
    meta: dict[str, Any] = {}
    for line in content.splitlines():
        line = line.strip().lstrip("﻿")
        if not line.startswith("#"):
            continue
        body = line[1:].strip()
        if "：" in body:
            key, value = body.split("：", 1)
        elif ":" in body:
            key, value = body.split(":", 1)
        elif "，" in body:
            key, value = body.split("，", 1)
        elif "," in body:
            key, value = body.split(",", 1)
        else:
            continue
        meta[key.strip()] = value.strip()
    if "文件版本" in meta:
        try:
            meta["文件版本"] = int(meta["文件版本"])
        except (TypeError, ValueError):
            meta["文件版本"] = 1
    return meta


def export_content(package_id: int, version: int | None = None) -> tuple[str, str]:
    """生成交班文件正文；保留班次、原巡逻编号与现场复查证据。

    指定历史版本且该版本已登记时，原样返回当时发送的附件，补报不会改写它。
    """
    detail = get_package(package_id)
    package = detail["package"]
    tasks = detail["tasks"]
    if version is not None:
        historical = next(
            (row for row in _package_files(package_id)
             if int(row.get("文件版本", 1)) == int(version)),
            None,
        )
        if historical is not None:
            return str(historical.get("快照") or ""), str(historical.get("文件名") or f"{package.get('交班单号')}_v{version}.csv")
    current = int(package.get("当前记录版本", 1) or 1)
    file_version = version or max(current, 1)
    fingerprint = fingerprint_for(package, tasks, file_version)
    lines = [
        "# 跨班交班单",
        f"# 交班单号：{package.get('交班单号')}",
        f"# 班次：{package.get('班次')}",
        f"# 原巡逻编号：{package.get('原巡逻编号')}",
        f"# 现场复查证据：{package.get('现场复查证据')}",
        f"# 指定接班队伍：{package.get('指定接班队伍')}",
        f"# 文件版本：{file_version}",
        f"# 文件指纹：{fingerprint}",
        "班次,原巡逻编号,现场复查证据,最新复查证据,路段,站点位置,覆盖范围,设备类型,复查结论,复查状态,任务状态,有效",
    ]
    for task in tasks:
        values = [
            package.get("班次", ""), task.get("原巡逻编号", ""), package.get("现场复查证据", ""),
            task.get("复查证据", ""), task.get("路段", ""), task.get("站点位置", ""),
            task.get("覆盖范围", ""), task.get("设备类型", ""), task.get("复查结论", ""),
            task.get("任务状态", ""), task.get("任务状态", ""),
            "是" if task.get("有效") else "否",
        ]
        lines.append(",".join(_csv_cell(value) for value in values))
    return "\n".join(lines) + "\n", f"{package.get('交班单号')}_v{file_version}.csv"


def _csv_cell(value: Any) -> str:
    text = str(value if value is not None else "")
    if any(char in text for char in ',"\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def register_export(package_id: int, *, uploader: str = "", version: int | None = None) -> dict[str, Any]:
    """登记一次导出并返回文件；同一版本重复导出复用原文件。"""
    package = _package(package_id)
    detail = get_package(package_id)
    current = int(package.get("当前记录版本", 1) or 1)
    file_version = version or max(current, 1)
    tasks = detail["tasks"]
    fingerprint = fingerprint_for(package, tasks, file_version)
    existing = next(
        (row for row in _package_files(package_id) if row.get("文件指纹") == fingerprint),
        None,
    )
    if existing:
        return existing
    return _register_file(
        package, version=file_version,
        file_name=f"{package.get('交班单号')}_v{file_version}.csv",
        uploader=uploader or str(package.get("签发人") or ""),
        source="签发导出",
        note="按当前记录重新导出的交班文件",
    )


def _resolve_file(values: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any]]:
    """定位导入的文件和交班包。返回 (file_row, package, parsed_meta)。"""
    content = str(values.get("文件内容") or values.get("content") or "")
    meta = _parse_content(content) if content else {}
    package: dict[str, Any] | None = None
    if values.get("package_id") is not None:
        package = store.find("handover_package", int(values["package_id"]))
    elif values.get("交班包ID") is not None:
        package = store.find("handover_package", int(values["交班包ID"]))
    elif values.get("交班单号"):
        package = _find_by("handover_package", 交班单号=str(values["交班单号"]))
    elif meta.get("交班单号"):
        package = _find_by("handover_package", 交班单号=meta["交班单号"])
    if package is None:
        raise HandoverError("无法识别交班单，请选择交班包或上传有效文件", 404)

    fingerprint = str(values.get("文件指纹") or meta.get("文件指纹") or "").strip()
    file_row = None
    if fingerprint:
        file_row = next(
            (row for row in _package_files(int(package["id"]))
             if str(row.get("文件指纹", "")).upper() == fingerprint.upper()),
            None,
        )
    if file_row is None:
        version = values.get("文件版本") or meta.get("文件版本") or 1
        try:
            version = int(version)
        except (TypeError, ValueError):
            version = 1
        file_row = _register_file(
            package, version=version,
            file_name=str(values.get("文件名") or meta.get("文件名") or f"{package.get('交班单号')}_上传_v{version}.csv"),
            uploader=str(values.get("操作人") or values.get("上传人") or ""),
            source="窗口上传",
            note="窗口上传的交班文件",
            fingerprint=fingerprint or None,
        )
    return file_row, package, meta


def import_package(values: dict[str, Any]) -> dict[str, Any]:
    """通信保障导入交班单：登记文件、复用或创建接管单，不重复登记站点任务。"""
    file_row, package, _meta = _resolve_file(values)
    assert package is not None and file_row is not None
    team = str(values.get("接班队伍") or values.get("指定接班队伍") or package.get("指定接班队伍") or "")
    operator = str(values.get("操作人") or "")

    tasks = _package_tasks(int(package["id"]))
    # 同一交班包重复导入：任务以 (巡逻编号, 路段) 唯一，存在即复用。
    seen: set[tuple[str, str]] = set()
    registered = []
    for task in tasks:
        key = (str(task.get("原巡逻编号")), str(task.get("路段")))
        if key in seen:
            continue
        seen.add(key)
        registered.append(task)

    receipt = _find_by("handover_receipt", package_id=int(package["id"]), 接班队伍=team)
    duplicated = receipt is not None
    if receipt is None:
        receipt = {
            "id": _next_id("handover_receipt"),
            "status": "待接管",
            "pending": True,
            "abnormal": False,
            "package_id": int(package["id"]),
            "交班单号": package.get("交班单号"),
            "接班队伍": team,
            "接受人": operator,
            "接受时间": "",
            "文件指纹": file_row.get("文件指纹"),
            "备注说明": "由通信保障导入交班单，等待指定队伍确认接管",
        }
        _rows("handover_receipt").append(receipt)
    else:
        receipt.setdefault("文件指纹", file_row.get("文件指纹"))

    valid_tasks = [task for task in registered if task.get("有效")]
    invalid_tasks = [task for task in registered if not task.get("有效")]
    file_is_effective = file_effective(file_row)
    message = "交班单已导入，请指定接班队伍确认接管"
    if duplicated:
        message = "同一交班包已导入，未重复登记站点任务"
    if not file_is_effective:
        message += "；该文件为历史失效版本，其中的复查不能用于确认架设，请使用最新导出或先补核"
    if invalid_tasks:
        message += f"；{len(invalid_tasks)} 条复查已失效，需补核后重新导出，暂不能确认架设"
    return {
        "package": dict(package),
        "file": {**dict(file_row), "是否有效": file_is_effective,
                 "status": "有效" if file_is_effective else "已失效"},
        "文件有效": file_is_effective,
        "receipt": dict(receipt),
        "tasks": [dict(task) for task in registered],
        "有效任务数": len(valid_tasks),
        "待补核任务数": len(invalid_tasks),
        "重复导入": duplicated,
        "message": message,
    }


def takeover(package_id: int, *, team: str, operator: str = "") -> dict[str, Any]:
    """指定接班队伍确认接管；同时为有效任务登记领取设备记录。"""
    package = _package(package_id)
    team = (team or "").strip()
    if not team:
        raise HandoverError("确认接管必须提供接班队伍", 403)
    if team != str(package.get("指定接班队伍", "")).strip():
        raise HandoverError(
            f"只有指定接班队伍「{package.get('指定接班队伍')}」可以确认接管", 403)
    receipt = _find_by("handover_receipt", package_id=package_id, 接班队伍=team)
    if receipt is None:
        receipt = {
            "id": _next_id("handover_receipt"),
            "status": "待接管",
            "pending": True,
            "abnormal": False,
            "package_id": package_id,
            "交班单号": package.get("交班单号"),
            "接班队伍": team,
            "接受人": operator,
            "接受时间": "",
            "文件指纹": package.get("文件指纹", ""),
            "备注说明": "",
        }
        _rows("handover_receipt").append(receipt)
    already = receipt.get("status") == "已接受"
    receipt["status"] = "已接受"
    receipt["pending"] = False
    receipt["abnormal"] = False
    receipt["接受人"] = operator or receipt.get("接受人") or ""
    receipt["接受时间"] = receipt.get("接受时间") or _now()
    receipt["备注说明"] = receipt.get("备注说明") or "已确认接管跨班交班单"

    created_claims = 0
    for task in _package_tasks(package_id):
        if _task_claims(int(task["id"])):
            continue
        claim = {
            "id": _next_id("equipment_claim"),
            "status": "待领取",
            "pending": True,
            "abnormal": not bool(task.get("有效")),
            "receipt_id": int(receipt["id"]),
            "package_id": package_id,
            "task_id": int(task["id"]),
            "交班单号": package.get("交班单号"),
            "原巡逻编号": task.get("原巡逻编号"),
            "路段": task.get("路段"),
            "站点位置": task.get("站点位置"),
            "设备类型": task.get("设备类型"),
            "领取人": operator,
            "领取时间": "",
            "交回时间": "",
            "有效": bool(task.get("有效")),
            "备注说明": "" if task.get("有效") else "复查已更正，不能领取器材，请交回任务",
        }
        _rows("equipment_claim").append(claim)
        created_claims += 1
    package["status"] = "已接受"
    package["pending"] = True
    return {
        "receipt": dict(receipt),
        "created_claims": created_claims,
        "message": ("该交班包已由指定队伍接管" if already else "已确认接管交班包") +
                   (f"；已登记 {created_claims} 条领取设备记录" if created_claims else ""),
        "detail": get_package(package_id),
    }


def list_receipts(*, team: str | None = None, package_id: int | None = None) -> list[dict[str, Any]]:
    """通信保障列表页：重开原领取记录时给出还能否领机、如何交回的说明。"""
    rows = list(_rows("handover_receipt"))
    if team:
        rows = [row for row in rows if row.get("接班队伍") == team]
    if package_id is not None:
        rows = [row for row in rows if int(row.get("package_id", 0)) == package_id]
    result = []
    for row in rows:
        package = store.find("handover_package", int(row["package_id"]))
        claims = [
            dict(claim) for claim in _rows("equipment_claim")
            if claim.get("receipt_id") == row.get("id")
        ]
        for claim in claims:
            task = store.find("handover_task", int(claim.get("task_id", 0)))
            claim["任务状态"] = task.get("任务状态") if task else "未知"
            claim["有效复查"] = bool(task.get("有效")) if task else False
            claim["可领取"] = (
                row.get("status") == "已接受"
                and claim.get("status") == "待领取"
                and bool(task and task.get("有效") and task.get("任务状态") == "待架设")
            )
            if claim["可领取"]:
                claim["领机说明"] = "复查有效，可确认领取器材"
            elif claim.get("status") == "已领取":
                claim["领机说明"] = "器材已领取；如复查失效，请从本记录交回器材和任务"
            elif task and task.get("任务状态") == "待补核":
                claim["领机说明"] = "复查已失效，不能领取器材；请交回已接受的任务，待补核后重新导出"
            elif claim.get("status") == "已交回":
                claim["领机说明"] = "任务已交回，无需再领取"
            else:
                claim["领机说明"] = "等待指定队伍确认接管后方可领取"
        item = dict(row)
        item["package_status"] = package.get("status") if package else "未知"
        item["班次"] = package.get("班次") if package else ""
        item["指定接班队伍"] = package.get("指定接班队伍") if package else ""
        item["领取记录"] = claims
        item["可领取数"] = sum(1 for claim in claims if claim["可领取"])
        item["不可领取数"] = sum(
            1 for claim in claims
            if claim.get("status") == "待领取" and not claim["可领取"]
        )
        if item["可领取数"]:
            item["领机说明"] = "可继续领取器材"
        elif item["不可领取数"]:
            item["领机说明"] = "复查已更正，暂不能领取；请交回已接受的任务"
        elif any(claim.get("status") == "已领取" for claim in claims):
            item["领机说明"] = "器材已领取，无需再领"
        else:
            item["领机说明"] = "无需领取器材"
        result.append(item)
    return result


def claim_action(claim_id: int, action: str, *, team: str = "", operator: str = "") -> dict[str, Any]:
    claim = store.find("equipment_claim", claim_id)
    if claim is None:
        raise HandoverError(f"领取记录 {claim_id} 不存在", 404)
    receipt = store.find("handover_receipt", int(claim.get("receipt_id", 0)))
    if receipt is None:
        raise HandoverError("领取记录未关联接管单", 404)
    package = store.find("handover_package", int(claim.get("package_id", 0)))
    if team and package and team != package.get("指定接班队伍"):
        raise HandoverError("只有指定接班队伍可以办理领取或交回", 403)
    task = store.find("handover_task", int(claim.get("task_id", 0)))

    if action == "确认领取":
        if receipt.get("status") != "已接受":
            raise HandoverError("接管单尚未确认接管，不能领取器材")
        if claim.get("status") == "已领取":
            return {"claim": dict(claim), "message": "该记录已领取器材"}
        if claim.get("status") == "已交回":
            raise HandoverError("任务已交回，不能领取器材")
        if not task or not task.get("有效") or task.get("任务状态") == "待补核":
            raise HandoverError(
                "复查已失效，不能领取器材；请交回已接受的任务，待补核后重新导出")
        claim["status"] = "已领取"
        claim["pending"] = False
        claim["abnormal"] = False
        claim["领取人"] = operator or claim.get("领取人") or ""
        claim["领取时间"] = _now()
        claim["备注说明"] = "器材已发放，可继续确认架设"
        if task:
            task["领取状态"] = "已领取"
        return {"claim": dict(claim), "message": "器材已实际领取，可继续确认架设"}

    if action in ("交回", "交回任务"):
        if claim.get("status") == "已交回":
            return {"claim": dict(claim), "message": "该记录已交回，无需重复操作"}
        claim["status"] = "已交回"
        claim["pending"] = False
        claim["abnormal"] = False
        claim["交回时间"] = _now()
        claim["交回人"] = operator or ""
        claim["备注说明"] = (
            "已交回已接受的领取记录" if claim.get("领取时间")
            else "尚未领取器材，已交回任务"
        )
        if task and task.get("任务状态") != "已架设":
            task["任务状态"] = "已交回"
            task["status"] = "已交回"
            task["pending"] = False
            task["备注说明"] = "接班队伍已交回任务"
        return {
            "claim": dict(claim),
            "message": "已交回任务和领取记录；如已领取器材，请按交回说明退回通信保障仓库",
        }

    raise HandoverError(f"不支持的领取动作：{action}")


def recheck_task(task_id: int, values: dict[str, Any]) -> dict[str, Any]:
    """对恢复有效复核查证：必须提供新的复查结论与证据，旧的失效复查不能直接复用。"""
    task = store.find("handover_task", task_id)
    if task is None:
        raise HandoverError(f"交班站点任务 {task_id} 不存在", 404)
    package = store.find("handover_package", int(task.get("package_id", 0)))
    if package is None:
        raise HandoverError("任务未关联交班包", 404)
    if task.get("任务状态") == "已架设":
        raise HandoverError("任务已架设，无需重复补核")
    conclusion = str(values.get("复查结论") or "").strip()
    evidence = str(values.get("复查证据") or values.get("现场复查证据") or "").strip()
    if not conclusion:
        raise HandoverError("补核必须填写最新复查结论")
    if not evidence:
        raise HandoverError("补核必须附上新的现场复查证据，不能沿用文件中的失效复查")
    patrol = store.find("patrol", int(task.get("巡逻记录ID", 0)))
    needed = values.get("架设必要")
    if needed is None:
        needed = True
    needed = bool(needed) if not isinstance(needed, str) else needed.lower() not in ("否", "false", "0", "无需")
    version = _current_patrol_version(int(task.get("巡逻记录ID", 0))) if patrol else int(package.get("当前记录版本", 1) or 1)
    task["复查结论"] = conclusion
    task["复查证据"] = evidence
    task["来源复查版本"] = version
    task["有效"] = True
    task["abnormal"] = False
    task["失效原因"] = ""
    if needed:
        task["任务状态"] = "待架设"
        task["status"] = "待架设"
        task["pending"] = True
    else:
        task["任务状态"] = "无需架设"
        task["status"] = "无需架设"
        task["pending"] = False
        task["备注说明"] = "补核确认该路段盲区已消除，无需架设"
        for claim in _task_claims(int(task["id"])):
            if claim.get("status") == "待领取":
                claim["status"] = "已交回"
                claim["pending"] = False
                claim["abnormal"] = False
                claim["交回时间"] = _now()
                claim["备注说明"] = "补核确认无需架设，领取记录自动关闭"
    for claim in _task_claims(int(task["id"])):
        if claim.get("status") == "待领取":
            claim["有效"] = True
            claim["abnormal"] = False
            claim["备注说明"] = "复查补核有效，可领取器材"
    # 补核生成新的记录版本，旧版本文件自动成为历史文件
    package["当前记录版本"] = max(int(package.get("当前记录版本", 1) or 1), version) + 1
    package["pending"] = True
    if all(
        item.get("任务状态") in ("已架设", "无需架设")
        for item in _package_tasks(int(package["id"]))
    ):
        package["status"] = "已完成"
        package["pending"] = False
    return {
        "task": dict(task),
        "package": dict(package),
        "message": "补核完成；请重新导出交班文件后再办理接管与架设",
    }


def _snapshot_has_invalid(file_row: dict[str, Any]) -> bool:
    try:
        payload = json.loads(str(file_row.get("快照") or ""))
    except (TypeError, ValueError):
        return False
    tasks = payload.get("站点任务")
    if not isinstance(tasks, list):
        return False
    return any(not task.get("有效", True) for task in tasks if isinstance(task, dict))


def file_effective(file_row: dict[str, Any]) -> bool:
    """文件是否仍可作为架设依据：版本不低于当前记录，且快照内没有失效复查。"""
    package = store.find("handover_package", int(file_row.get("package_id", 0)))
    current = int(package.get("当前记录版本", 1) or 1) if package else 1
    if int(file_row.get("文件版本", 1) or 1) < current:
        return False
    if _snapshot_has_invalid(file_row):
        return False
    return True


def confirm_erection(task_id: int, *, team: str = "", operator: str = "") -> dict[str, Any]:
    """确认架设：只有复查有效、已接管且器材已领取的待架设任务可以完成。"""
    task = store.find("handover_task", task_id)
    if task is None:
        raise HandoverError(f"交班站点任务 {task_id} 不存在", 404)
    package = store.find("handover_package", int(task.get("package_id", 0)))
    if package is None:
        raise HandoverError("任务未关联交班包", 404)
    if team and team != package.get("指定接班队伍"):
        raise HandoverError("只有指定接班队伍可以确认架设", 403)
    if task.get("任务状态") == "已架设":
        return {"task": dict(task), "message": "该路段已经确认架设"}
    if not task.get("有效") or task.get("任务状态") == "待补核":
        raise HandoverError(
            "文件中的复查已失效，不能用于确认架设；请补核并重新导出后再办理")
    if task.get("任务状态") == "已交回":
        raise HandoverError("任务已交回，不能确认架设")
    receipt = _find_by("handover_receipt", package_id=int(package["id"]))
    if receipt is None or receipt.get("status") != "已接受":
        raise HandoverError("接班队伍尚未确认接管，不能确认架设")
    claims = _task_claims(int(task["id"]))
    if not claims or not any(claim.get("status") == "已领取" for claim in claims):
        raise HandoverError("尚未实际领取器材，不能确认架设")

    station = {
        "id": _next_id("comm_tower"),
        "status": "运行中",
        "pending": False,
        "abnormal": False,
        "disaster_event_id": None,
        "站点位置": task.get("站点位置"),
        "覆盖范围": task.get("覆盖范围"),
        "设备类型": task.get("设备类型"),
        "信号强度": "已开通",
        "架设时间": _now(),
        "维护人员": receipt.get("接班队伍"),
        "站点状态": "运行中",
        "备注说明": f"由跨班交班单{package.get('交班单号')}接管架设（原巡逻{task.get('原巡逻编号')}）",
        "交班单号": package.get("交班单号"),
        "原巡逻编号": task.get("原巡逻编号"),
    }
    _rows("comm_tower").append(station)
    task["任务状态"] = "已架设"
    task["status"] = "已架设"
    task["pending"] = False
    task["abnormal"] = False
    task["有效"] = True
    task["架设时间"] = station["架设时间"]
    task["架设人员"] = operator or receipt.get("接班队伍")
    task["通信站id"] = station["id"]
    task["备注说明"] = "已按交班单完成真实路段架设"
    if all(
        t.get("任务状态") in ("已架设", "无需架设")
        for t in _package_tasks(int(package["id"]))
    ):
        package["status"] = "已完成"
        package["pending"] = False
    return {"task": dict(task), "station": station, "message": "已确认架设并登记通信站"}


def list_tasks(*, package_id: int | None = None, status: str | None = None, team: str = "") -> list[dict[str, Any]]:
    rows = list(_rows("handover_task"))
    if package_id is not None:
        rows = [row for row in rows if int(row.get("package_id", 0)) == package_id]
    if status:
        rows = [row for row in rows if row.get("任务状态") == status]
    result = []
    for row in rows:
        package = store.find("handover_package", int(row.get("package_id", 0)))
        item = dict(row)
        item["交班单号"] = package.get("交班单号") if package else ""
        item["指定接班队伍"] = package.get("指定接班队伍") if package else ""
        item["可确认架设"] = bool(row.get("有效")) and row.get("任务状态") == "待架设"
        result.append(item)
    return result


def list_files(*, package_id: int | None = None) -> list[dict[str, Any]]:
    rows = list(_rows("handover_file"))
    if package_id is not None:
        rows = [row for row in rows if int(row.get("package_id", 0)) == package_id]
    # 历史文件各自可查：列表不合并同指纹的版本，按版本与上传时间保留；
    # 是否有效按当前记录版本动态计算，旧文件自动标记为历史失效。
    result = []
    for row in rows:
        item = dict(row)
        item["是否有效"] = file_effective(row)
        item["status"] = "有效" if item["是否有效"] else "已失效"
        item["abnormal"] = not item["是否有效"]
        result.append(item)
    return sorted(result, key=lambda row: (int(row.get("package_id", 0)), int(row.get("文件版本", 1)), int(row.get("id", 0))))


def can_view_file(file_id: int, viewer_team: str) -> bool:
    file_row_data = file_row(file_id)
    package = store.find("handover_package", int(file_row_data.get("package_id", 0)))
    if package is None:
        return False
    return (viewer_team or "").strip() == str(package.get("指定接班队伍", "")).strip()


def file_row(file_id: int) -> dict[str, Any]:
    row = store.find("handover_file", file_id)
    if row is None:
        raise HandoverError(f"交班文件 {file_id} 不存在", 404)
    return row


def view_file(file_id: int, *, viewer_team: str = "", authorized: bool = False) -> dict[str, Any]:
    file_row = store.find("handover_file", file_id)
    if file_row is None:
        raise HandoverError(f"交班文件 {file_id} 不存在", 404)
    package = store.find("handover_package", int(file_row.get("package_id", 0)))
    if package is None:
        raise HandoverError("交班文件未关联交班包", 404)
    if _file_view_limited(package, viewer_team, authorized):
        return _hazard_view(package, file_row)
    file_view = dict(file_row)
    file_view["是否有效"] = file_effective(file_row)
    file_view["status"] = "有效" if file_view["是否有效"] else "已失效"
    return {
        "文件": file_view,
        "package": dict(package),
        "任务": [dict(task) for task in _package_tasks(int(package["id"]))],
        "limited_view": False,
        "提示": "已按指定接班队伍权限查看完整交班文件",
    }
