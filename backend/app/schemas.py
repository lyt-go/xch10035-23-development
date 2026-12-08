"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 终测交割等跨模块动作携带的现场上下文（时间、经办人、幂等键）
    event_time: str | None = None
    operator: str | None = None
    idempotency_key: str | None = None
    context: dict[str, Any] | None = None


# ============================================================
# 终测交割回执工作流契约
# ============================================================

class DeathRegisterPayload(BaseModel):
    tree_code: str | None = None
    entry_id: int | None = None
    death_time: str | None = None
    reporter: str | None = None
    source: str | None = None
    remark: str | None = None
    idempotency_key: str | None = None
    actor: str | None = None


class ObservationReportPayload(BaseModel):
    reported_at: str | None = None
    operator: str | None = None
    remark: str | None = None


class ObservationAttachPayload(BaseModel):
    tree_code: str
    observation_no: str | None = None
    value_text: str | None = None
    value_cm: float | str | None = None
    measure_at: str | None = None
    measurer: str | None = None
    kind: str | None = None
    misattached: bool | None = None
    source: str | None = None
    operator: str | None = None
    remark: str | None = None
    report_state: str = "已回报"
    delivery_state: str | None = None


class DispositionPayload(BaseModel):
    disposition: str
    reason: str | None = None
    operator: str | None = None


class IssueReceiptPayload(BaseModel):
    tree_code: str
    adopted_observation_id: int | None = None
    decision: str | None = None
    handler: str | None = None
    conclusion: str | None = None
    successor: str | None = None
    remark: str | None = None
    actor: str | None = None


class PatrolApplicationPayload(BaseModel):
    tree_code: str
    requested_ranger: str
    shift_date: str | None = None
    shift_name: str | None = None
    tree_name: str | None = None
    applicant: str | None = None
    remark: str | None = None
    applied_at: str | None = None


class PatrolAssignPayload(BaseModel):
    assigned_ranger: str | None = None
    operator: str | None = None
