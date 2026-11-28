"""口味画像与持续学习（2026-11-28）。

盯住的规则：
  · 推测的口味要 ≥3 条净依据、来自 ≥2 个处境才生效；人亲口说的一条就生效
  · 反向信号抵消依据，跌下阈值回到观察中；90 天没有新依据减半
  · 口味只作默认倾向：不进简报的 must / must_not，不进每轮关键词召回
  · 某维度停用后推测的不再生效，人说的照常
  · 聊天抽取里带 taste_facet 的走画像、不再存成项目记忆；人审带理由的决定 → 口味 + 心得
  · 新口味第一次生效只提示一次；旧记忆文件照常加载
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from aigc_agent.capabilities.memory.agent import MemoryAgent, parse_memories, taste_items
from aigc_agent.capabilities.memory.brief import build_brief
from aigc_agent.capabilities.memory.experience import LESSON, list_kind
from aigc_agent.capabilities.memory.learner import TasteRecorder
from aigc_agent.capabilities.memory.profile import (
    DECAY_DAYS,
    TASTE,
    add_signal,
    build_profile,
    is_active,
    normalize_facet,
    set_facet_enabled,
    taste_block,
    taste_note,
)
from aigc_agent.capabilities.memory.store import Memory, MemoryStore, Polarity, Source
from aigc_agent.harness.events.bus import EventBus, EventType


def _sig(store, content="结局偏爱留白，不说破", ref="r1", session="p1@d1", **kw):
    return add_signal(
        store, facet=kw.pop("facet", "结局"), content=content, origin_ref=ref,
        session=session, **kw,
    )


class FakeGateway:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[tuple[str, str]] = []

    async def chat(self, role, messages):
        self.calls.append((role, messages[-1]["content"]))
        return SimpleNamespace(text=self.text)


# ---------------------------------------------------------------- 生效规则


def test_推测口味要三条依据且跨两个处境才生效(tmp_path):
    store = MemoryStore(tmp_path)
    r = _sig(store, ref="a", session="p1@d1")
    _sig(store, ref="b", session="p1@d1")
    r = _sig(store, ref="c", session="p1@d1")
    assert not r.became_active and not is_active(r.memory)  # 三条但都在同一处境
    r = _sig(store, ref="d", session="p2@d2")
    assert r.became_active and is_active(r.memory)
    assert len(build_profile(store).active) == 1
    # 同一个依据重复报不算数
    m = store.get(r.memory.id)
    _sig(store, ref="d", session="p2@d2")
    assert len(store.get(m.id).evidence) == 4


def test_人亲口说的一条就生效(tmp_path):
    store = MemoryStore(tmp_path)
    r = _sig(store, content="讨厌用旁白解释真相", facet="叙事结构",
             polarity=Polarity.NEGATIVE, source=Source.HUMAN)
    assert r.became_active
    assert "不要：讨厌用旁白解释真相" in build_profile(store).pin_text()


def test_反向信号抵消后回到观察中(tmp_path):
    store = MemoryStore(tmp_path)
    for ref, s in (("a", "x@1"), ("b", "y@2"), ("c", "z@3")):
        r = _sig(store, ref=ref, session=s)
    assert is_active(r.memory)
    w = _sig(store, content="不喜欢结局留白不说破", ref="n1", session="q@4",
             polarity=Polarity.NEGATIVE)
    assert r.memory.id in w.weakened
    old = store.get(r.memory.id)
    assert not is_active(old)
    assert old in build_profile(store).watching


def test_九十天没有新依据减半(tmp_path):
    store = MemoryStore(tmp_path)
    for ref, s in (("a", "x@1"), ("b", "y@2"), ("c", "z@3")):
        r = _sig(store, ref=ref, session=s)
    m = store.get(r.memory.id)
    assert is_active(m)
    later = time.time() + (DECAY_DAYS + 1) * 86400
    assert not is_active(m, now=later)


def test_停用维度只停推测的(tmp_path):
    store = MemoryStore(tmp_path)
    for ref, s in (("a", "x@1"), ("b", "y@2"), ("c", "z@3")):
        _sig(store, ref=ref, session=s)
    _sig(store, content="结局必须有反转", ref="h", session="h@1", source=Source.HUMAN)
    set_facet_enabled(store, "结尾", enabled=False)  # 「结尾」归一到「结局」
    active = build_profile(store).active
    assert [m.content for m in active] == ["结局必须有反转"]
    set_facet_enabled(store, "结局", enabled=True)
    assert len(build_profile(store).active) == 2


def test_维度名归一():
    assert normalize_facet("结尾") == "结局"
    assert normalize_facet("画面色调") == "视觉风格"
    assert normalize_facet("对白") == "台词语言"
    assert normalize_facet("乱七八糟") == "题材"


# ---------------------------------------------------------------- 隔离：口味不是硬约束


def test_口味不进简报硬约束也不进每轮召回(tmp_path):
    store = MemoryStore(tmp_path)
    _sig(store, content="不要旁白解释真相", facet="叙事结构",
         polarity=Polarity.NEGATIVE, source=Source.HUMAN, terms=["旁白"])
    brief = build_brief(store)
    assert brief.empty
    assert store.recall(["旁白"]) == []
    assert store.recall(["旁白"], kinds=(TASTE,))  # 显式要才给


def test_旧记忆文件照常加载(tmp_path):
    old = {"id": "mem_0000000001", "layer": "account", "content": "开头别写硬广",
           "keywords": [{"term": "硬广", "polarity": "negative", "category": "constraint"}],
           "source": "human", "created_at": time.time()}
    (tmp_path / "mem_0000000001.json").write_text(json.dumps(old, ensure_ascii=False),
                                                  encoding="utf-8")
    store = MemoryStore(tmp_path)
    m = store.get("mem_0000000001")
    assert m.kind == "" and m.evidence == []
    assert "开头别写硬广" in build_brief(store).must_not[0]


def test_口味段落给创作工具(tmp_path):
    store = MemoryStore(tmp_path)
    assert taste_block(store) == "" and taste_note(lambda: taste_block(store)) == ""
    _sig(store, source=Source.HUMAN)
    note = taste_note(lambda: taste_block(store))
    assert "用户口味" in note and "以本次为准" in note
    assert taste_note(lambda: 1 / 0) == ""  # 取不到不挡创作


# ---------------------------------------------------------------- 学习来源


def test_抽取里带口味维度的走画像不存项目记忆():
    raw = json.dumps([
        {"content": "本剧控制在十二集", "terms": ["集数"], "category": "constraint"},
        {"content": "偏好开放式结局", "terms": ["结局"], "category": "preference",
         "taste_facet": "结局", "polarity": "positive"},
    ], ensure_ascii=False)
    assert [m.content for m in parse_memories(raw, "t")] == ["本剧控制在十二集"]
    assert [x["content"] for x in taste_items(raw)] == ["偏好开放式结局"]


async def test_滑窗抽取记口味信号(tmp_path):
    store = MemoryStore(tmp_path)
    gw = FakeGateway(json.dumps([{"content": "偏好开放式结局", "terms": ["结局"],
                                  "category": "preference", "taste_facet": "结局"}],
                                ensure_ascii=False))
    agent = MemoryAgent(gw, store, project_id="p1")
    await agent.extract_now("用户：结尾别说破", "turns:0-4")
    tastes = [m for m in store.all() if m.kind == TASTE]
    assert len(tastes) == 1 and tastes[0].sessions[0].startswith("p1@")
    assert not [m for m in store.all() if not m.kind]


async def test_人审理由归纳成口味和心得(tmp_path):
    store = MemoryStore(tmp_path)
    gw = FakeGateway(json.dumps({
        "tastes": [{"facet": "叙事结构", "content": "不喜欢用旁白解释真相",
                    "polarity": "negative", "terms": ["旁白"]}],
        "lessons": [{"content": "悬疑短剧里用物件揭示真相比旁白解释更容易被采纳",
                     "topic": "悬疑", "terms": ["悬疑"]}],
    }, ensure_ascii=False))
    agent = MemoryAgent(gw, store, project_id="p1")
    n = await agent.review_now("剧本", "revise", "旁白把真相全说了，没意思", "review:r#a->b")
    assert n == 2
    assert [m.content for m in store.all() if m.kind == TASTE] == ["不喜欢用旁白解释真相"]
    lesson = list_kind(store, LESSON)[0]
    assert lesson.source is Source.INFERRED and lesson.evidence == ["review:r#a->b"]
    assert "旁白把真相全说了" in gw.calls[0][1]


async def test_同一心得再出现只加依据(tmp_path):
    store = MemoryStore(tmp_path)
    lesson = "悬疑短剧里用物件揭示真相比旁白解释更容易被采纳"
    body = {"tastes": [], "lessons": [{"content": lesson}]}
    agent = MemoryAgent(FakeGateway(json.dumps(body, ensure_ascii=False)), store)
    await agent.review_now("剧本", "revise", "理由一", "ref1")
    await agent.review_now("剧本", "adopt", "理由二", "ref2")
    lessons = list_kind(store, LESSON)
    assert len(lessons) == 1 and lessons[0].evidence == ["ref1", "ref2"]


def test_人审记录器只收人做的带理由的决定():
    submitted = []
    fake = SimpleNamespace(
        submit_review=lambda stage, decision, reason, origin: submitted.append(
            (stage, decision, reason)) or True
    )
    bus = EventBus()
    rec = TasteRecorder(fake)
    rec.attach(bus)

    def fire(**data):
        rec._on_event(SimpleNamespace(type=EventType.CHECKPOINT_DECIDED, data=data))

    fire(node="review", target_node="剧本", decision="adopt", reason="", decided_by="human")
    fire(node="review", target_node="剧本", decision="adopt", reason="很好", decided_by="auto")
    fire(node="review", target_node="剧本", decision="revise", reason="太直白", decided_by="human")
    fire(node="风格选择", target_node="", decision="adopt", reason="选冷色那版", decided_by="human")
    assert submitted == [("剧本", "revise", "太直白"), ("风格选择", "adopt", "选冷色那版")]


async def test_生效提示只发一次(tmp_path):
    store = MemoryStore(tmp_path)
    agent = MemoryAgent(FakeGateway("[]"), store, project_id="p1")
    seen: list[Memory] = []
    agent.on_taste_active = seen.append
    agent.record_taste("结局", "结局偏爱留白不说破", stated=True)
    agent.record_taste("结局", "结局偏爱留白不说破", stated=True)
    assert len(seen) == 1


@pytest.mark.parametrize("stated,active", [(True, True), (False, False)])
def test_主agent记口味(tmp_path, stated, active):
    store = MemoryStore(tmp_path)
    agent = MemoryAgent(FakeGateway("[]"), store, project_id="p1")
    m = agent.record_taste("视觉风格", "偏爱冷色调低饱和", stated=stated)
    assert is_active(m) is active
    assert (m.source is Source.HUMAN) is stated
