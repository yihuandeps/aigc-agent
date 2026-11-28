"""阅历：用户经历库、创作心得、creative_context、人生体验库 skill、审美投喂，
以及口味注入创作工具（2026-11-28）。

  · 存经历每次都按 L-external 问人（模型不能替用户同意）；使用级别随条目走
  · 经历和心得不进简报、不进每轮召回、不进 search_library（隐私）
  · creative_context 一次给齐：口味、经历（带级别）、心得、数据复盘、人生体验库参考篇
  · 写剧本 / 扩写 / 短视频简报 / 多版本候选的 prompt 都带上用户口味
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from aigc_agent.capabilities.memory.brief import build_brief
from aigc_agent.capabilities.memory.experience import (
    LESSON,
    STORY,
    add_lesson,
    find_stories,
    list_kind,
    save_story,
)
from aigc_agent.capabilities.memory.profile import add_signal, taste_block
from aigc_agent.capabilities.memory.store import Layer, Memory, MemoryStore, Source
from aigc_agent.capabilities.retrieval import MemorySource
from aigc_agent.capabilities.skill_hub import SkillHub
from aigc_agent.domain.functions.creative import LIFE_SKILL, CreativeFunctions
from aigc_agent.domain.functions.fanout import FanOutFunctions
from aigc_agent.domain.lines import get_line
from aigc_agent.harness.events.bus import EventBus
from aigc_agent.harness.tools.provider import PermissionLevel
from aigc_agent.harness.tools.registry import ToolRegistry

ROOT = Path(__file__).resolve().parents[1]


def _story(store, **kw):
    base = {"summary": "大学时在火锅店打工，凌晨收档后和后厨大哥一起吃员工餐",
            "details": "锅底剩的毛肚、塑料凳、空调滴水", "emotion": "累但踏实",
            "life_stage": "大学", "usage": "inspire", "tags": ["火锅", "打工"]}
    base.update(kw)
    return save_story(store, **base)


# ---------------------------------------------------------------- 经历库


def test_经历带级别且只走专门入口(tmp_path):
    store = MemoryStore(tmp_path)
    m = _story(store)
    assert m.kind == STORY and m.usage == "inspire" and m.source is Source.HUMAN
    assert m.layer is Layer.ACCOUNT
    # 不进简报、不进每轮召回
    assert build_brief(store).empty
    assert store.recall(["火锅"]) == []
    assert find_stories(store, "火锅店的故事")[0].id == m.id


async def test_经历不进search_library(tmp_path):
    store = MemoryStore(tmp_path)
    _story(store)
    hits = await MemorySource(store).search("火锅 打工", "all", 10)
    assert hits == []


def test_未知级别按只借灵感(tmp_path):
    store = MemoryStore(tmp_path)
    assert _story(store, usage="随便").usage == "inspire"
    with pytest.raises(ValueError):
        _story(store, summary="短")


async def test_存经历每次都当场问人(tmp_path):
    store = MemoryStore(tmp_path)
    reg = ToolRegistry(EventBus())
    reg.register(CreativeFunctions(store))
    await reg.refresh()
    meta = reg.meta_for_call("save_life_story", {"summary": "第一次一个人去外地看病",
                                                 "usage": "private"})
    assert meta.permission is PermissionLevel.EXTERNAL
    assert "第一次一个人去外地看病" in meta.summary and "只用于理解用户" in meta.summary
    assert reg.meta("creative_context").permission is PermissionLevel.READ


# ---------------------------------------------------------------- 心得


def test_心得来源区分数据和人审(tmp_path):
    store = MemoryStore(tmp_path)
    a = add_lesson(store, content="悬疑短剧里用物件揭示真相更容易被采纳", topic="悬疑",
                   evidence_ref="review:1")
    assert a.source is Source.INFERRED and a.kind == LESSON
    b = add_lesson(store, content="悬疑短剧里用物件揭示真相更容易被采纳", evidence_ref="metrics:x",
                   from_data=True)
    assert b.id == a.id and b.source is Source.DATA and len(b.evidence) == 2
    assert add_lesson(store, content="太短", evidence_ref="x") is None
    assert build_brief(store).empty


# ---------------------------------------------------------------- creative_context


async def test_creative_context一次给齐(tmp_path):
    store = MemoryStore(tmp_path)
    add_signal(store, facet="结局", content="结局偏爱留白不说破", origin_ref="h",
               session="s", source=Source.HUMAN)
    _story(store)
    _story(store, summary="第一次给爸妈转账交房租时手在抖", usage="private", tags=["房租"])
    add_lesson(store, content="打工题材里写清钱数和时间点比写辛苦更打动人", topic="打工",
               evidence_ref="review:1")
    store.put(Memory(layer=Layer.ACCOUNT, content="强作品：前三秒有冲突", source=Source.DATA,
                     origin_ref="metrics:pkg1"))
    hub = SkillHub(ROOT / "skills")
    hub.load()
    fns = CreativeFunctions(store, skills=hub)
    r = await fns.invoke("creative_context", {"topic": "火锅店打工的短剧"})
    assert r.ok, r.error
    c = r.content
    assert "结局偏爱留白不说破" in c
    assert "火锅店打工" in c and "只借情绪和细节" in c
    assert "写清钱数和时间点" in c
    assert "前三秒有冲突" in c
    assert LIFE_SKILL in c and "人生阶段" in c
    assert "偏离" in c  # 提醒给一个偏离口味的方向


async def test_没有经历时提示问一个经历问题(tmp_path):
    fns = CreativeFunctions(MemoryStore(tmp_path))
    r = await fns.invoke("creative_context", {"topic": "随便"})
    assert "只问一个" in r.content


async def test_record_taste工具(tmp_path):
    store = MemoryStore(tmp_path)
    from aigc_agent.capabilities.memory.agent import MemoryAgent

    agent = MemoryAgent(SimpleNamespace(), store, project_id="p")
    fns = CreativeFunctions(store, agent)
    r = await fns.invoke("record_taste", {"facet": "视觉风格", "content": "偏爱冷色调低饱和"})
    assert r.ok and "观察中" in r.content
    r = await fns.invoke("record_taste", {"facet": "节奏", "content": "前三秒必须有冲突",
                                          "stated": True})
    assert "已生效" in r.content
    assert (await CreativeFunctions(store).invoke(
        "record_taste", {"facet": "节奏", "content": "xxxx"})).ok is False


async def test_存经历工具落库(tmp_path):
    store = MemoryStore(tmp_path)
    r = await CreativeFunctions(store).invoke(
        "save_life_story", {"summary": "小时候在外婆家过暑假，晚上听收音机", "usage": "direct"}
    )
    assert r.ok and "可直接写进作品" in r.content
    assert list_kind(store, STORY)[0].usage == "direct"


# ---------------------------------------------------------------- 口味注入创作工具


class _CaptureGw:
    def __init__(self):
        self.prompts: list[str] = []

    async def chat(self, role, messages):
        self.prompts.append(messages[-1]["content"])
        return SimpleNamespace(text="", finish_reason="stop", usage=None, cost=0)


async def test_写剧本带口味(tmp_path):
    from aigc_agent.domain.assets.store import AssetStore
    from aigc_agent.domain.functions.drama import DramaFunctions

    store = MemoryStore(tmp_path / "m")
    add_signal(store, facet="结局", content="结局偏爱留白不说破", origin_ref="h", session="s",
               source=Source.HUMAN)
    gw = _CaptureGw()
    fns = DramaFunctions(gw, AssetStore(), registry=None, catalog=None)
    fns.taste_source = lambda: taste_block(store)
    await fns.invoke("drama_write", {"idea": "一个外卖骑手捡到一部手机"})
    assert gw.prompts and "结局偏爱留白不说破" in gw.prompts[0]


async def test_多版本候选共享口味(tmp_path):
    from aigc_agent.domain.assets.store import AssetStore

    store = MemoryStore(tmp_path)
    add_signal(store, facet="台词语言", content="台词要口语化不端着", origin_ref="h",
               session="s", source=Source.HUMAN)
    seen: dict[str, str] = {}

    async def run_many(defn, tasks, context="", concurrency=4):
        seen["context"] = context
        return SimpleNamespace(ok=0, total=len(tasks), duration_ms=0, cost=None,
                               results=[SimpleNamespace(ok=False, text="", error="x")] * len(tasks),
                               diffs=[[]] * len(tasks))

    fns = FanOutFunctions(SimpleNamespace(run_many=run_many), AssetStore())
    fns.taste_source = lambda: taste_block(store)
    await fns.invoke("fan_out_candidates", {"task": "写文案", "angles": ["a"], "context": "背景"})
    assert seen["context"].startswith("背景") and "台词要口语化不端着" in seen["context"]


# ---------------------------------------------------------------- 人生体验库 skill


def test_人生体验库可加载且只在创作产线出现():
    hub = SkillHub(ROOT / "skills")
    hub.load()
    skill = next(s for s in hub.available if s.name == LIFE_SKILL)
    assert skill.active and skill.tokens <= 3000
    assert len(skill.references) == 8 and all(r.purpose for r in skill.references)
    for line in ("drama", "douyin", "ad"):
        assert LIFE_SKILL in {s.name for s in hub.candidates(get_line(line).content_type)}


# ---------------------------------------------------------------- 审美投喂


def _ref_args(**kw):
    base = {
        "title": "雨夜便利店", "medium": "短视频", "source": "E:/片段/a.mp4",
        "why": "冷白顶光和大量留白，把孤独拍得很安静",
        "analysis": "构图色彩光线：冷白顶光，人物只占画面三分之一\n节奏剪辑：长镜头为主",
        "takeaways": [
            {"facet": "视觉风格", "content": "冷白顶光加大量留白"},
            {"facet": "节奏", "content": "长镜头为主少切换"},
        ],
    }
    base.update(kw)
    return base


async def test_投喂存样本并记做法(tmp_path):
    from aigc_agent.capabilities.memory.experience import REF

    store = MemoryStore(tmp_path)
    fns = CreativeFunctions(store)
    r = await fns.invoke("save_aesthetic_ref", _ref_args())
    assert r.ok, r.error
    ref = list_kind(store, REF)[0]
    assert ref.content.startswith("《雨夜便利店》（短视频 · 喜欢）")
    assert "依据：看过画面" in ref.detail and "长镜头为主" in ref.detail
    # 不进简报、不进每轮召回、不进素材检索
    assert build_brief(store).empty and store.recall(["便利店"]) == []
    assert await MemorySource(store).search("雨夜便利店", "all", 5) == []
    # 做法记成观察中的口味（一部作品不够）
    p = __import__("aigc_agent.capabilities.memory.profile", fromlist=["x"]).build_profile(store)
    assert not p.active and {m.facet for m in p.watching} == {"视觉风格", "节奏"}


async def test_三部作品共有的做法成为口味(tmp_path):
    from aigc_agent.capabilities.memory.profile import build_profile

    store = MemoryStore(tmp_path)
    seen = []
    fns = CreativeFunctions(store, SimpleNamespace(on_taste_active=seen.append))
    for title in ("雨夜便利店", "清晨渡口", "空房间"):
        r = await fns.invoke("save_aesthetic_ref", _ref_args(title=title))
        assert r.ok
    assert "成为你的口味" in r.content
    active = {m.content for m in build_profile(store).active}
    assert active == {"冷白顶光加大量留白", "长镜头为主少切换"}
    assert len(seen) == 2


async def test_用户亲口说的点一次生效_不喜欢的作品记成反面(tmp_path):
    from aigc_agent.capabilities.memory.profile import build_profile

    store = MemoryStore(tmp_path)
    fns = CreativeFunctions(store)
    await fns.invoke("save_aesthetic_ref", _ref_args(
        title="某爆款鸡汤", liked=False, why="配乐煽情过度，台词全是金句",
        user_comment="受不了这种强行感动",
        takeaways=[{"facet": "情感基调", "content": "煽情配乐强行感动", "from_user": True}],
    ))
    m = build_profile(store).active[0]
    assert m.facet == "情感基调" and m.keywords[0].polarity.value == "negative"
    assert "不要：" in build_profile(store).pin_text()


async def test_creative_context带上投喂的作品(tmp_path):
    store = MemoryStore(tmp_path)
    fns = CreativeFunctions(store)
    await fns.invoke("save_aesthetic_ref", _ref_args())
    r = await fns.invoke("creative_context", {"topic": "便利店夜班的短片"})
    assert "投喂过的作品" in r.content and "雨夜便利店" in r.content
    assert "冷白顶光，人物只占画面三分之一" in r.content


def test_投喂指令():
    from aigc_agent.domain.functions.creative import FEED_PREFIXES, feed_instruction

    assert "/投喂" in FEED_PREFIXES
    text = feed_instruction("https://v.douyin.com/abc 喜欢它的冷色调")
    assert "https://v.douyin.com/abc 喜欢它的冷色调" in text
    assert "save_aesthetic_ref" in text and "fetch_douyin" in text


async def test_作品名不重复加书名号(tmp_path):
    from aigc_agent.capabilities.memory.experience import REF

    store = MemoryStore(tmp_path)
    await CreativeFunctions(store).invoke(
        "save_aesthetic_ref", _ref_args(title="《花样年华》（王家卫，2000）", medium="影视")
    )
    assert list_kind(store, REF)[0].content.startswith("《花样年华（王家卫，2000）》（影视")
