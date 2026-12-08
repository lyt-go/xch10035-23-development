"""古树登记领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

「登记死亡」不再只是改状态：它同时开具一棵树唯一的生效死亡登记回执，
并启动终测交割案卷（见 app.services.final_delivery），支持中断后恢复。

死亡登记具有终局性：同一棵树存在生效死亡回执后，「确认建档」「标记濒危」等
通用动作不得把档案状态改离「已死亡」，保证在途观测与死亡确认交错时
一棵树只保留一个生效死亡登记。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class TreeRegisterService(BaseModuleService):
    MODULE = "tree_register"
    ENTITY = "古树档案"
    OPERATION_TERM = "确认建档"
    ACTION_HOLD = None
    LIST_FIELDS = ["古树编号", "树种名称", "树龄估算", "胸径CM", "树高M", "冠幅M", "保护等级", "备注说明"]
    REQUIRED_FIELDS = ["古树编号", "树种名称", "树龄估算"]
    STATUS_ORDER = ["待登记", "已建档", "濒危关注", "已死亡"]
    ACTION_RULES = {"确认建档": "已建档", "标记濒危": "濒危关注", "登记死亡": "已死亡"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "登记死亡":
            # 延迟导入，避免服务注册表与终测交割服务之间的循环导入
            from app.services.final_delivery import DeliveryError, final_delivery_service

            ctx = context or {}
            try:
                result = final_delivery_service.register_death(
                    entry_id=entry_id,
                    death_time=ctx.get("event_time") or None,
                    reporter=ctx.get("operator") or None,
                    remark=ctx.get("remark") or None,
                    idempotency_key=ctx.get("idempotency_key") or None,
                    source="古树登记·登记死亡动作",
                    actor=ctx.get("operator") or None,
                )
            except DeliveryError as exc:
                return None, str(exc)
            receipt = result.get("receipt") or {}
            suffix = f"（死亡回执 {receipt.get('receipt_no')}）" if receipt else ""
            return result["entry"], f"{result['message']}{suffix}"

        # 死亡终局保护：已有生效死亡回执（或状态已是已死亡）时，其他状态动作一律拒绝
        from app.services.ledger import ledger

        tree_code = str(entry.get("古树编号") or "")
        death_receipt = ledger.get_death_receipt(tree_code) if tree_code else None
        if death_receipt is not None or entry.get("status") == "已死亡":
            receipt_no = death_receipt.get("receipt_no") if death_receipt else entry.get("死亡回执编号") or ""
            return None, (
                f"古树 {tree_code} 已确认死亡"
                + (f"（生效死亡登记回执 {receipt_no}）" if receipt_no else "")
                + "，死亡登记为该树唯一终局状态，「"
                + action
                + "」不得覆盖死亡结论；死亡前最终观测请在终测交割回执中办理"
            )
        return super().run_action(entry_id, action, context)
