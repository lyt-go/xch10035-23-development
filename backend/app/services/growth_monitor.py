"""生长监测领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

终测交割扩展：

- 古树已登记死亡后，生长监测的结论动作（确认正常/标记衰退/提交评估）不得再把
  观测改成生长结论，死亡前最终评估统一由「终测交割回执」接办。
- 被标记为事后误挂或已处置（驳回/作废/隔离）的观测，任何时候都不得形成生长结论，
  尤其不能用 10:03 一类死后误挂把已死亡古树恢复成「生长正常」。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.ledger import ledger
from app.services.final_delivery import (
    DELIV_MISATTACH,
    DELIV_QUARANTINED,
    DELIV_REJECTED,
    DELIV_VOID,
)


class GrowthMonitorService(BaseModuleService):
    MODULE = "growth_monitor"
    ENTITY = "监测记录"
    OPERATION_TERM = "确认正常"
    ACTION_HOLD = None
    LIST_FIELDS = ["监测编号", "古树编号", "新梢长度", "叶色评级", "花果数量", "病虫害等级", "监测人", "监测日期"]
    REQUIRED_FIELDS = ["监测编号", "古树编号", "新梢长度"]
    STATUS_ORDER = ["已监测", "生长正常", "生长衰退", "已评估"]
    ACTION_RULES = {"确认正常": "生长正常", "标记衰退": "生长衰退", "提交评估": "已评估"}
    NEGATIVE_ACTIONS = []

    _CONCLUSION_ACTIONS = {"确认正常", "标记衰退", "提交评估"}
    _BLOCKED_DELIVERY_STATES = {DELIV_MISATTACH, DELIV_REJECTED, DELIV_VOID, DELIV_QUARANTINED}

    def _run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action in self._CONCLUSION_ACTIONS:
            tree_code = str(entry.get("古树编号") or "")
            death_receipt = ledger.get_death_receipt(tree_code) if tree_code else None
            is_misattached = (
                entry.get("观测性质") == "事后误挂"
                or entry.get("误挂标记") is True
                or entry.get("交割状态") in self._BLOCKED_DELIVERY_STATES
            )
            if is_misattached:
                return None, (
                    f"观测 {entry.get('监测编号')} 是死亡确认后的误挂/已处置记录"
                    f"（交割状态：{entry.get('交割状态') or '误挂'}），不得形成生长结论；"
                    "10:03 一类误挂不能作为终测依据，也不能恢复生长正常，请在终测交割案卷中处置"
                )
            if death_receipt is not None:
                return None, (
                    f"古树 {tree_code} 已确认死亡（死亡回执 {death_receipt.get('receipt_no')}，"
                    f"死亡时间 {death_receipt.get('death_time')}），其观测只能由终测交割回执作"
                    "死亡前最终评估归档；已死亡古树不能通过「" + action + "」恢复生长正常"
                )
        return super()._run_action(entry_id, action, context)
