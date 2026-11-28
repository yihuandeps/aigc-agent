"""阅历：用户自己的经历（story）与 agent 的创作心得（lesson）（2026-11-28）。

经历是隐私：
  · 只在用户确认后写入（save_life_story 工具走人工确认门）；
  · 只存本地，不进每轮召回、不进简报、不进发布包；
  · 每条带使用级别 —— direct 可以直接写进作品 / inspire 只借情绪和细节 / private 只帮 agent 理解你。

心得是 agent 自己从做过的项目里总结的「什么做法在什么题材里被采纳、被打回、数据好」：
  · 有数据支撑标 data，只来自人审标 inferred；
  · 不 pin，聊创意时由 creative_context 按主题取。
"""

from __future__ import annotations

import re
import time

from .brief import _similar
from .store import Category, Keyword, Layer, Memory, MemoryStore, Polarity, Source

STORY = "story"
LESSON = "lesson"

USAGES = {
    "direct": "可直接写进作品",
    "inspire": "只借情绪和细节，不照搬事件",
    "private": "只用于理解用户，不写进作品",
}
DEFAULT_USAGE = "inspire"
MAX_LESSONS_PER_REFLECTION = 2

_SPLIT = re.compile(r"[\s，。！？、；：,.!?;:\n\"'“”（）()【】\[\]「」]+")


def _terms(*texts: str, extra: list[str] | None = None) -> list[str]:
    out: list[str] = [t.strip() for t in (extra or []) if t and t.strip()]
    for text in texts:
        out.extend(p for p in _SPLIT.split(text or "") if 2 <= len(p) <= 12)
    return list(dict.fromkeys(out))[:10]


def save_story(
    store: MemoryStore,
    *,
    summary: str,
    details: str = "",
    emotion: str = "",
    life_stage: str = "",
    usage: str = DEFAULT_USAGE,
    tags: list[str] | None = None,
) -> Memory:
    """写一条用户经历。调用方负责先拿到用户同意。"""
    body = " ".join((summary or "").split())
    if len(body) < 4:
        raise ValueError("经历摘要太短")
    usage = usage if usage in USAGES else DEFAULT_USAGE
    parts = [body]
    if details.strip():
        parts.append(f"细节：{details.strip()}")
    if emotion.strip():
        parts.append(f"情绪：{emotion.strip()}")
    return store.put(
        Memory(
            layer=Layer.ACCOUNT,
            kind=STORY,
            facet=life_stage.strip(),
            usage=usage,
            content="；".join(parts),
            keywords=[
                Keyword(term=t, polarity=Polarity.NEUTRAL, category=Category.TOPIC,
                        origin_quote=body[:60])
                for t in _terms(body, emotion, life_stage, extra=tags)
            ],
            origin_ref="human:story",
            source=Source.HUMAN,
            confidence=1.0,
            updated_at=time.time(),
        )
    )


def add_lesson(
    store: MemoryStore,
    *,
    content: str,
    topic: str = "",
    evidence_ref: str,
    session: str = "",
    from_data: bool = False,
    terms: list[str] | None = None,
) -> Memory | None:
    """记一条创作心得。说的是同一件事就给旧条目加依据，不重复存。"""
    body = " ".join((content or "").split())
    if len(body) < 8:
        return None
    for m in store.all():
        if m.kind == LESSON and _similar(m.content, body):
            if evidence_ref not in m.evidence:
                m.evidence.append(evidence_ref)
            if session and session not in m.sessions:
                m.sessions.append(session)
            if from_data:
                m.source = Source.DATA
            m.weight = min(3.0, m.weight + 0.3)
            m.updated_at = time.time()
            return store.put(m)
    return store.put(
        Memory(
            layer=Layer.ACCOUNT,
            kind=LESSON,
            facet=topic.strip(),
            content=body,
            keywords=[
                Keyword(term=t, polarity=Polarity.NEUTRAL, category=Category.TOPIC,
                        origin_quote=body[:60])
                for t in _terms(body, topic, extra=terms)
            ],
            origin_ref=evidence_ref,
            evidence=[evidence_ref],
            sessions=[session] if session else [],
            source=Source.DATA if from_data else Source.INFERRED,
            confidence=0.8 if from_data else 0.6,
            updated_at=time.time(),
        )
    )


def _find(store: MemoryStore, kind: str, topic: str, limit: int) -> list[Memory]:
    items = [m for m in store.all() if m.kind == kind]
    if not items:
        return []
    q = (topic or "").strip()
    if q:
        terms = store.match_terms(q)
        hits = store.recall(terms, limit=limit, kinds=(kind,), touch=True) if terms else []
        if hits:
            return hits
        key = "".join(q.split())
        hits = [m for m in items if any(g in m.content for g in _SPLIT.split(key) if len(g) >= 2)]
        if hits:
            return hits[:limit]
    # 没主题或对不上：给最近的几条，让模型自己判断能不能用
    return sorted(items, key=lambda m: m.updated_at or m.created_at, reverse=True)[:limit]


def find_stories(store: MemoryStore, topic: str = "", limit: int = 4) -> list[Memory]:
    return _find(store, STORY, topic, limit)


def find_lessons(store: MemoryStore, topic: str = "", limit: int = 4) -> list[Memory]:
    return _find(store, LESSON, topic, limit)


def render_story(m: Memory) -> str:
    stage = f"[{m.facet}] " if m.facet else ""
    rule = USAGES.get(m.usage or DEFAULT_USAGE, USAGES[DEFAULT_USAGE])
    return f"- {stage}{m.content}（{rule}）`{m.id}`"


def render_lesson(m: Memory) -> str:
    src = "有数据支撑" if m.source is Source.DATA else f"{len(m.evidence)} 次人审"
    topic = f"[{m.facet}] " if m.facet else ""
    return f"- {topic}{m.content}（{src}）`{m.id}`"


def list_kind(store: MemoryStore, kind: str) -> list[Memory]:
    return sorted(
        (m for m in store.all() if m.kind == kind),
        key=lambda m: m.updated_at or m.created_at,
        reverse=True,
    )


# ---------------------------------------------------------------- 审美样本（用户投喂的作品）

REF = "ref"

MEDIUMS = ("短视频", "影视", "图片", "文字")
BASES = {
    "media": "看过画面 / 听过声音",
    "text": "读过原文",
    "knowledge": "凭公开资料和常识，没看到原片",
}

# 一份拆解该覆盖的维度。模型按作品挑相关的写，不必每项都填
AESTHETIC_DIMENSIONS = (
    "叙事结构", "人物", "镜头语言", "构图色彩光线", "节奏剪辑", "声音音乐", "台词文案", "情绪基调",
)


def save_reference(
    store: MemoryStore,
    *,
    title: str,
    medium: str,
    why: str,
    analysis: str,
    source: str = "",
    liked: bool = True,
    user_comment: str = "",
    basis: str = "media",
    tags: list[str] | None = None,
) -> Memory:
    """存一条审美样本。只存拆解和短引用，不存原作内容。"""
    name = " ".join((title or "").split())
    # 模型常自带书名号（「《花样年华》（王家卫）」），去掉外层再统一加，避免《《…》》
    name = name.replace("《", "").replace("》", "").strip()
    if len(name) < 2:
        raise ValueError("作品名太短")
    body = " ".join((why or "").split())
    if len(body) < 4:
        raise ValueError("一句话说清它好（或不好）在哪")
    medium = medium if medium in MEDIUMS else "短视频"
    basis = basis if basis in BASES else "media"
    verdict = "喜欢" if liked else "不喜欢"
    head = f"《{name}》（{medium} · {verdict}）：{body}"
    lines = [f"依据：{BASES[basis]}"]
    if source:
        lines.append(f"来源：{source}")
    if user_comment.strip():
        lines.append(f"用户的话：{user_comment.strip()}")
    lines.append(analysis.strip())
    return store.put(
        Memory(
            layer=Layer.ACCOUNT,
            kind=REF,
            facet=medium,
            content=head,
            detail="\n".join(lines),
            keywords=[
                Keyword(
                    term=t,
                    polarity=Polarity.POSITIVE if liked else Polarity.NEGATIVE,
                    category=Category.TOPIC,
                    origin_quote=(user_comment or body)[:60],
                )
                for t in _terms(name, body, extra=tags)
            ],
            origin_ref=f"feed:{source or name}",
            source=Source.HUMAN,  # 用户亲自投喂的
            confidence=1.0,
            usage="liked" if liked else "disliked",
            updated_at=time.time(),
        )
    )


def find_references(store: MemoryStore, topic: str = "", limit: int = 4) -> list[Memory]:
    return _find(store, REF, topic, limit)


def render_reference(m: Memory, full: bool = False) -> str:
    line = f"- {m.content} `{m.id}`"
    if full and m.detail:
        line += "\n" + "\n".join(f"    {x}" for x in m.detail.splitlines() if x.strip())
    return line
