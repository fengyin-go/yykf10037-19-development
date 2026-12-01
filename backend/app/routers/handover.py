"""跨班交班路由：巡逻签发交班包、通信保障导入接管、领取设备与确认架设。

固定前缀必须先于通用 /api/{module} 路由注册；否则 /api/handover/... 会被
通用资源路由的动态段抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services import handover

router = APIRouter(prefix="/api/handover", tags=["跨班交班"])


class PackageCreate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class SupplementCreate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class ImportCreate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class TeamAction(BaseModel):
    team: str = ""
    operator: str = ""
    action: str = ""


class ErectRequest(BaseModel):
    team: str = ""
    operator: str = ""


class RecheckRequest(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class ExportRequest(BaseModel):
    uploader: str = ""
    version: int | None = None


def _call(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except handover.HandoverError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error


@router.get("/packages")
def list_packages(
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
) -> dict[str, Any]:
    """交班包列表：任务数、待补核与有效待架设数量一并返回。"""
    return {"items": handover.list_packages(status=status, keyword=keyword)}


@router.post("/packages")
def create_package(payload: PackageCreate) -> dict[str, Any]:
    """从巡逻发现签发跨班交班单，生成第 1 版交班文件。"""
    return _call(handover.create_package, payload.values)


@router.get("/packages/{package_id}")
def get_package(package_id: int) -> dict[str, Any]:
    return _call(handover.get_package, package_id)


@router.post("/packages/{package_id}/supplements")
def create_supplement(package_id: int, payload: SupplementCreate) -> dict[str, Any]:
    """补报复查更正；只更新巡逻记录与任务，不改动已发送附件。"""
    values = dict(payload.values)
    values.setdefault("package_id", package_id)
    return _call(handover.supplement, values)


@router.post("/packages/{package_id}/takeover")
def takeover(package_id: int, payload: TeamAction) -> dict[str, Any]:
    """通信保障导入跨班交班单后，由指定接班队伍确认接管。"""
    return _call(handover.takeover, package_id, team=payload.team, operator=payload.operator)


@router.get("/packages/{package_id}/export")
def export_package(package_id: int, version: int | None = Query(default=None)) -> StreamingResponse:
    """导出交班文件，保留班次、原巡逻编号与现场复查证据。"""
    content, filename = _call(handover.export_content, package_id, version)
    return StreamingResponse(
        iter([content]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/packages/{package_id}/exports")
def register_export(package_id: int, payload: ExportRequest) -> dict[str, Any]:
    """登记一次交班文件导出，返回可被通信保障导入的文件指纹。"""
    file_row = _call(
        handover.register_export, package_id,
        uploader=payload.uploader, version=payload.version)
    return {"file": file_row}


@router.post("/imports")
def import_package(payload: ImportCreate) -> dict[str, Any]:
    """通信保障导入交班单：登记文件、复用接管单、不重复登记站点任务。"""
    return _call(handover.import_package, payload.values)


@router.get("/receipts")
def list_receipts(
    team: str | None = Query(default=None),
    package_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """通信保障列表页：重开原领取记录，判断能否领机以及如何交回。"""
    return {"items": handover.list_receipts(team=team, package_id=package_id)}


@router.post("/claims/{claim_id}/actions")
def claim_action(claim_id: int, payload: TeamAction) -> dict[str, Any]:
    """领取或交回设备；复查失效时不允许确认领取。"""
    return _call(
        handover.claim_action, claim_id,
        payload.action, team=payload.team, operator=payload.operator)


@router.post("/tasks/{task_id}/recheck")
def recheck_task(task_id: int, payload: RecheckRequest) -> dict[str, Any]:
    """补核失效复查：必须提交新的复查结论和证据，补核后重新导出再接管。"""
    return _call(handover.recheck_task, task_id, payload.values)


@router.post("/tasks/{task_id}/erection")
def confirm_erection(task_id: int, payload: ErectRequest) -> dict[str, Any]:
    """确认架设：复查必须有效、已接管且器材已实际领取。"""
    return _call(handover.confirm_erection, task_id, team=payload.team, operator=payload.operator)


@router.get("/tasks")
def list_tasks(
    package_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    return {"items": handover.list_tasks(package_id=package_id, status=status)}


@router.get("/files")
def list_files(package_id: int | None = Query(default=None)) -> dict[str, Any]:
    """历史交班文件按版本各自可查，不合并同指纹版本。"""
    return {"items": handover.list_files(package_id=package_id)}


@router.get("/files/{file_id}/download")
def download_file(file_id: int, viewer_team: str = Query(default="")) -> StreamingResponse:
    """下载交班文件原件；仅指定接班队伍可下载，附件内容不会被补报改写。"""
    if not _call(handover.can_view_file, file_id, viewer_team):
        raise HTTPException(status_code=403, detail="只有指定接班队伍可以下载交班文件")
    file_row = _call(handover.file_row, file_id)
    content = str(file_row.get("快照") or "")
    filename = str(file_row.get("文件名") or f"handover_{file_id}.csv")
    return StreamingResponse(
        iter([content]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/files/{file_id}")
def view_file(
    file_id: int,
    viewer_team: str = Query(default=""),
) -> dict[str, Any]:
    """打开交班文件；只有指定接班队伍能查看完整内容，其他只能看已有隐患。"""
    return _call(handover.view_file, file_id, viewer_team=viewer_team)
