"""用户口味画像：风格与剧本偏好，从证据里持续学（2026-11-28）。

和普通记忆的区别：

- 普通记忆一事一条，人说的「不要」直接进避雷硬约束；
- 口味是**按维度聚合、随证据加强或回落**的倾向。它自动生效，但只作「默认倾向」
  pin 进上下文 —— 用户当次的要求永远优先，也永远不进 must / must_not。

生效规则：
  · 用户明说的（source=human）一条就生效；
  · 推测的要 ≥ ACTIVE_MIN_EVIDENCE 条净依据，且来自 ≥ ACTIVE_MIN_SESSIONS 个不同会话 / 项目
    —— 一次对话里反复说同一件事只算一次处境，跨项目还这么选才算口味；
  · 反向信号（打回、改掉）抵消依据，净值跌下阈值就回到「观察中」；
  · DECAY_DAYS 天没有新依据，净依据减半（不删除，重新出现时接着累计）；
  · 某个维度被用户停用（/口味 关 结局）后，该维度推测出的口味不再自动生效，人说的照常。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .brief import _similar
from .store import Category, Keyword, Layer, Memory, MemoryStore, Polarity, Source

FACETS: tuple[str, ...] = (
    "题材",
    "叙事结构",
    "结局",
    "节奏",
    "人物",
    "情感基调",
    "台词语言",
    "视觉风格",
    "镜头运镜",
    "禁区",
)

ACTIVE_MIN_EVIDENCE = 3
ACTIVE_MIN_SESSIONS = 2
DECAY_DAYS = 90.0
PIN_LIMIT = 8

TASTE = "taste"
TASTE_OFF = "taste_off"


def session_key(project_id: str = "", now: float | None = None) -> str:
    """「不同处境」的口径：项目 + 日期。同一天同一个项目里反复说算一次，
    换天或换项目还这么选才算口味。"""
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now))
    return f"{project_id or '-'}@{day}"


def normalize_facet(raw: str) -> str:
    """模型给的维度名不在表里就归到最接近的一个；实在对不上记成「题材」以外的通用桶。"""
    v = (raw or "").strip()
    if v in FACETS:
        return v
    for f in FACETS:
        if f in v or v in f:
            return f
    aliases = {
        "风格": "视觉风格", "画面": "视觉风格", "色调": "视觉风格", "运镜": "镜头运镜",
        "镜头": "镜头运镜", "对白": "台词语言", "台词": "台词语言", "语言": "台词语言",
        "文风": "台词语言", "角色": "人物", "人设": "人物", "主角": "人物", "结尾": "结局",
        "开头": "叙事结构", "结构": "叙事结构", "反转": "叙事结构", "情绪": "情感基调",
        "基调": "情感基调", "调性": "情感基调", "类型": "题材", "选题": "题材",
        "不要": "禁区", "雷区": "禁区",
    }
    for k, f in aliases.items():
        if k in v:
            return f
    return "题材"


def net_evidence(m: Memory, now: float | None = None) -> float:
    """净依据 = 支持 − 反对；太久没有新依据就减半。"""
    now = time.time() if now is None else now
    net = float(len(m.evidence) - len(m.counter))
    last = m.updated_at or m.created_at
    if net > 0 and now - last > DECAY_DAYS * 86400:
        net /= 2
    return net


def disabled_facets(store: MemoryStore) -> set[str]:
    return {m.facet for m in store.all() if m.kind == TASTE_OFF}


def is_active(m: Memory, disabled: set[str] | None = None, now: float | None = None) -> bool:
    if m.kind != TASTE or not m.alive:
        return False
    net = net_evidence(m, now)
    if m.source is Source.HUMAN:
        return net > 0  # 人明说过；被后来的反向信号抵消了就不再生效
    if disabled and m.facet in disabled:
        return False
    return net >= ACTIVE_MIN_EVIDENCE and len(set(m.sessions)) >= ACTIVE_MIN_SESSIONS


def _polarity(m: Memory) -> Polarity:
    return m.keywords[0].polarity if m.keywords else Polarity.NEUTRAL


def _strip_negation(text: str) -> str:
    out = text
    for w in ("不喜欢", "讨厌", "不要", "别", "不想", "避免", "偏好", "喜欢", "倾向", "更爱"):
        out = out.replace(w, "")
    return out


@dataclass
class SignalResult:
    memory: Memory
    became_active: bool = False
    weakened: list[str] = field(default_factory=list)  # 被这次信号抵消的旧口味 id


def add_signal(
    store: MemoryStore,
    *,
    facet: str,
    content: str,
    polarity: Polarity = Polarity.POSITIVE,
    origin_ref: str,
    session: str,
    quote: str = "",
    terms: list[str] | None = None,
    source: Source = Source.INFERRED,
) -> SignalResult | None:
    """记一条口味信号。同维度、说的是同一件事、方向相同 → 给旧条目加依据；
    方向相反 → 给旧条目记反对，同时给新方向加依据。返回这次落到的条目。"""
    body = " ".join((content or "").split())
    if len(body) < 4:
        return None
    facet = normalize_facet(facet)
    now = time.time()
    disabled = disabled_facets(store)
    same_facet = [m for m in store.all() if m.kind == TASTE and m.facet == facet]
    weakened: list[str] = []

    target: Memory | None = None
    for m in same_facet:
        if not _similar(_strip_negation(m.content), _strip_negation(body)):
            continue
        if _polarity(m) is polarity:
            target = m
        else:
            # 方向相反：这条信号是对旧口味的反对票
            if origin_ref not in m.counter:
                m.counter.append(origin_ref)
                store.put(m)
                weakened.append(m.id)

    if target is None:
        kw_terms = [t for t in (terms or []) if t and len(t) <= 12][:6] or [facet]
        target = Memory(
            layer=Layer.ACCOUNT,
            kind=TASTE,
            facet=facet,
            content=body,
            keywords=[
                Keyword(term=t, polarity=polarity, category=Category.PREFERENCE,
                        origin_quote=(quote or body)[:60])
                for t in dict.fromkeys(kw_terms)
            ],
            origin_ref=origin_ref,
            source=source,
            confidence=1.0 if source is Source.HUMAN else 0.6,
            weight=1.0,
        )
        before = False
    else:
        before = is_active(target, disabled, now)
        if source is Source.HUMAN and target.source is not Source.HUMAN:
            target.source = Source.HUMAN  # 人亲口确认过，从此按人说的算
            target.confidence = 1.0

    if origin_ref not in target.evidence:
        target.evidence.append(origin_ref)
    if session and session not in target.sessions:
        target.sessions.append(session)
    target.updated_at = now
    store.put(target)
    return SignalResult(
        memory=target,
        became_active=(not before) and is_active(target, disabled, now),
        weakened=weakened,
    )


def set_facet_enabled(store: MemoryStore, facet: str, enabled: bool) -> str:
    """/口味 关 <维度> / /口味 开 <维度>。返回规范化后的维度名。"""
    facet = normalize_facet(facet)
    offs = [m for m in store.all() if m.kind == TASTE_OFF and m.facet == facet]
    if enabled:
        for m in offs:
            store.forget(m.id)
    elif not offs:
        store.put(
            Memory(
                layer=Layer.ACCOUNT,
                kind=TASTE_OFF,
                facet=facet,
                content=f"「{facet}」维度不自动学口味",
                origin_ref="human:/口味",
                source=Source.HUMAN,
                confidence=1.0,
            )
        )
    return facet


@dataclass
class TasteProfile:
    active: list[Memory] = field(default_factory=list)
    watching: list[Memory] = field(default_factory=list)
    disabled: set[str] = field(default_factory=set)

    @property
    def empty(self) -> bool:
        return not (self.active or self.watching)

    @staticmethod
    def _line(m: Memory, now: float) -> str:
        mark = "不要：" if _polarity(m) is Polarity.NEGATIVE else ""
        who = "你说过" if m.source is Source.HUMAN else f"{net_evidence(m, now):g} 次依据"
        return f"{mark}{m.content}（{m.facet} · {who}）"

    def pin_text(self, limit: int = PIN_LIMIT) -> str:
        """每轮 pin 的形态：只有已生效的，明确是默认倾向而不是规矩。"""
        if not self.active:
            return ""
        now = time.time()
        lines = [f"- {self._line(m, now)}" for m in self.active[:limit]]
        return (
            "## 用户口味（默认倾向，用户当次的要求优先；聊创意时可以提一个偏离它的方向）\n"
            + "\n".join(lines)
        )

    def render(self) -> str:
        """/口味 看的完整版：按维度分组，带记忆 id，方便 /忘掉。"""
        if self.empty and not self.disabled:
            return "还没有学到口味。多聊几次、多审几版，或直接 /记住 一句偏好。"
        now = time.time()
        out: list[str] = []
        for title, items in (("已生效", self.active), ("观察中", self.watching)):
            if not items:
                continue
            out.append(f"### {title}")
            for f in FACETS:
                group = [m for m in items if m.facet == f]
                for m in group:
                    out.append(f"- [{f}] {self._line(m, now)}  `{m.id}`")
        if self.disabled:
            out.append("### 停用自动学习的维度\n- " + "、".join(sorted(self.disabled)))
        return "\n".join(out)


def build_profile(store: MemoryStore, now: float | None = None) -> TasteProfile:
    now = time.time() if now is None else now
    disabled = disabled_facets(store)
    active: list[Memory] = []
    watching: list[Memory] = []
    for m in store.all():
        if m.kind != TASTE:
            continue
        if is_active(m, disabled, now):
            active.append(m)
        elif net_evidence(m, now) > 0:
            watching.append(m)

    def rank(m: Memory) -> tuple[int, float, float]:
        return (
            1 if m.source is Source.HUMAN else 0,
            net_evidence(m, now),
            m.updated_at or m.created_at,
        )

    active.sort(key=rank, reverse=True)
    watching.sort(key=rank, reverse=True)
    return TasteProfile(active=active, watching=watching, disabled=disabled)


def taste_block(store: MemoryStore | None, limit: int = PIN_LIMIT) -> str:
    """给创作工具的 prompt 用的一段口味说明；没有就空串。"""
    if store is None:
        return ""
    return build_profile(store).pin_text(limit)


def taste_note(source) -> str:
    """创作工具的 prompt 尾巴：用户口味（默认倾向）。取不到就空串，不挡创作。"""
    if source is None:
        return ""
    try:
        text = (source() or "").strip()
    except Exception:  # noqa: BLE001
        return ""
    if not text:
        return ""
    return (
        f"\n\n{text}\n"
        "（以上是用户长期的口味，作为默认倾向；本次任务说明里明确写了的以本次为准。）"
    )
