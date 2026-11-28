"""持续学习：人审决策 → 口味信号 + 创作心得（2026-11-28）。

RejectionRecorder 只把打回理由存成项目层避雷；这里换个角度读同一个事件：
用户为什么采纳、为什么打回，往往透露的是跨项目的口味，也是 agent 下次做同类内容的经验。

  · 只看人做的决定（/auto 自动采纳的不算 —— 那不是用户的判断）；
  · 只看带理由的（光点「采纳」没有信息量）；
  · 决策类环节（选风格、选方案）也看：「选第二版，冷一点的」正是口味；
  · 归纳交给 MemoryAgent 的异步队列，不阻塞人审。
"""

from __future__ import annotations

from typing import Any

from ...harness.events.bus import Event, EventBus, EventType


class TasteRecorder:
    def __init__(self, mem_agent: Any) -> None:
        self.mem_agent = mem_agent
        self.submitted: list[str] = []

    def attach(self, bus: EventBus) -> None:
        bus.subscribe(self._on_event)

    def _on_event(self, ev: Event) -> None:
        if ev.type is not EventType.CHECKPOINT_DECIDED:
            return
        d = ev.data
        if str(d.get("decided_by") or "human") == "auto":
            return
        reason = str(d.get("reason") or "").strip()
        if not reason:
            return
        node = str(d.get("node") or "")
        target = str(d.get("target_node") or "")
        stage = target or node
        run = d.get("run") or f"turn{d.get('turn', '')}"
        origin = f"review:{run}#{node}->{target}:{d.get('decision', '')}"
        if self.mem_agent.submit_review(stage, str(d.get("decision") or ""), reason, origin):
            self.submitted.append(origin)
