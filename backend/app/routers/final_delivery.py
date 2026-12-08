"""终测交割回执接口：生长监测接办死亡前最终评估的统一入口。

路由全部位于 ``/api/final-delivery`` 下，注册顺序先于通用资源路由，
避免 ``/api/{module}`` 把固定路径吞掉。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import (
    DeathRegisterPayload,
    DispositionPayload,
    IssueReceiptPayload,
    ObservationAttachPayload,
    ObservationReportPayload,
    PatrolApplicationPayload,
    PatrolAssignPayload,
)
from app.services.final_delivery import DeliveryError, final_delivery_service

router = APIRouter(prefix="/api/final-delivery", tags=["终测交割"])


def _ok(message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": True, "message": message, **extra}


def _fail(exc: DeliveryError) -> dict[str, Any]:
    # 与通用动作接口一致：业务失败返回 200 + ok=False，由前端展示可读原因
    return {"ok": False, "message": str(exc)}


@router.get("/todos")
def delivery_todos() -> dict[str, Any]:
    """生长监测待办列表：每个死亡案的阶段、未归测量、候选观测、误挂与回执状态。"""
    return final_delivery_service.list_todos()


@router.get("/cases/{tree_code}")
def delivery_case(tree_code: str) -> dict[str, Any]:
    """古树登记死亡详情 / 终测案卷：回执、观测、班次、邻树申请与事件时间线。"""
    case = final_delivery_service.build_case(tree_code)
    if case["tree"] is None and case["death_receipt"] is None:
        raise HTTPException(status_code=404, detail=f"未找到古树 {tree_code} 的终测交割案卷")
    return case


@router.get("/death-receipts/{tree_code}")
def get_death_receipt(tree_code: str) -> dict[str, Any]:
    """按古树编号恢复死亡登记回执（浏览器中断重开后调用）。"""
    receipt = final_delivery_service.get_death_receipt(tree_code)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"古树 {tree_code} 尚无生效死亡登记回执")
    return receipt


@router.get("/receipts/{tree_code}")
def get_final_receipt(tree_code: str) -> dict[str, Any]:
    """按古树编号恢复终测交割回执（含实际采用的死前观测编号与班次决定）。"""
    receipt = final_delivery_service.get_final_receipt(tree_code)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"古树 {tree_code} 尚未开具终测交割回执")
    return receipt


@router.post("/death-registrations")
def register_death(payload: DeathRegisterPayload) -> dict[str, Any]:
    """登记死亡并开具唯一死亡登记回执（重复/并发上报幂等合并）。"""
    try:
        result = final_delivery_service.register_death(
            tree_code=payload.tree_code,
            entry_id=payload.entry_id,
            death_time=payload.death_time,
            reporter=payload.reporter,
            source=payload.source,
            remark=payload.remark,
            idempotency_key=payload.idempotency_key,
            actor=payload.actor,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(
        result["message"],
        duplicated=result["duplicated"],
        receipt=result["receipt"],
        entry=result["entry"],
    )


@router.post("/observations/attach")
def attach_observation(payload: ObservationAttachPayload) -> dict[str, Any]:
    """挂接一条观测（可用于补录现场实测或模拟 10:03 事后误挂）。"""
    try:
        entry = final_delivery_service.create_observation(
            tree_code=payload.tree_code,
            observation_no=payload.observation_no,
            value_text=payload.value_text,
            value_cm=payload.value_cm,
            measure_at=payload.measure_at,
            measurer=payload.measurer,
            kind=payload.kind,
            misattached=payload.misattached,
            source=payload.source,
            operator=payload.operator,
            remark=payload.remark,
            report_state=payload.report_state,
            delivery_state=payload.delivery_state,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(f"观测 {entry.get('监测编号')} 已挂接到 {entry.get('古树编号')}", observation=entry)


@router.post("/observations/{obs_id}/report")
def report_observation(obs_id: int, payload: ObservationReportPayload) -> dict[str, Any]:
    """回报一条已实测未回报的在途观测。"""
    try:
        result = final_delivery_service.report_observation(
            obs_id,
            reported_at=payload.reported_at,
            operator=payload.operator,
            remark=payload.remark,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(
        result["message"],
        duplicated=result.get("duplicated", False),
        observation=result["observation"],
    )


@router.post("/observations/{obs_id}/dispose")
def dispose_observation(obs_id: int, payload: DispositionPayload) -> dict[str, Any]:
    """录入人员处置未采用/误挂观测。"""
    try:
        result = final_delivery_service.dispose_observation(
            obs_id,
            disposition=payload.disposition,
            reason=payload.reason,
            operator=payload.operator,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(result["message"], observation=result["observation"])


@router.post("/receipts/issue")
def issue_receipt(payload: IssueReceiptPayload) -> dict[str, Any]:
    """开具终测交割回执：采用死前观测并确认原班去留。"""
    try:
        result = final_delivery_service.issue_receipt(
            tree_code=payload.tree_code,
            adopted_observation_id=payload.adopted_observation_id,
            decision=payload.decision,
            handler=payload.handler,
            conclusion=payload.conclusion,
            successor=payload.successor,
            remark=payload.remark,
            actor=payload.actor,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(
        result["message"],
        duplicated=result.get("duplicated", False),
        receipt=result["receipt"],
        case=result.get("case"),
    )


@router.post("/patrol-applications")
def create_patrol_application(payload: PatrolApplicationPayload) -> dict[str, Any]:
    """登记邻树对同一班次巡护的申请。"""
    try:
        result = final_delivery_service.create_patrol_application(
            tree_code=payload.tree_code,
            requested_ranger=payload.requested_ranger,
            shift_date=payload.shift_date,
            shift_name=payload.shift_name,
            tree_name=payload.tree_name,
            applicant=payload.applicant,
            remark=payload.remark,
            applied_at=payload.applied_at,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(
        result["message"],
        duplicated=result.get("duplicated", False),
        application=result["application"],
    )


@router.post("/patrol-applications/{app_no}/assign")
def assign_patrol_application(app_no: str, payload: PatrolAssignPayload) -> dict[str, Any]:
    """批准邻树派班；原树终测未闭合时返回派班冲突。"""
    try:
        result = final_delivery_service.assign_patrol_application(
            app_no,
            assigned_ranger=payload.assigned_ranger,
            operator=payload.operator,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return _ok(
        result["message"],
        duplicated=result.get("duplicated", False),
        application=result["application"],
        shift_task=result.get("shift_task"),
    )
