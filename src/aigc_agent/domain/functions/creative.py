"""聊创意用的三个工具（2026-11-28）：

  creative_context   一次取齐：已生效口味 + 相关经历（标注能不能直接用）+ 创作心得 + 数据复盘
                     + 人生体验库的推荐参考篇。聊点子、想方向、问「怎么更好」时先调它
  record_taste       用户透露了跨项目的口味（挑了哪版、改了哪里、说了喜欢什么）当场记一条信号
  save_life_story    用户讲了自己的真实经历、并同意保存时记下。**每次都当场问人**（L-external），
                     模型不能替用户同意
  save_aesthetic_ref 用户投喂看过的作品（/投喂）：模型先用现有工具看片 / 读文，
                     拆解后调它存成审美样本，
                     拆出的「可复用做法」按维度记成口味信号 —— 几部作品共有的做法就成了用户的审美
"""

from __future__ import annotations

import time
from typing import Any

from ...capabilities.memory.experience import (
    AESTHETIC_DIMENSIONS,
    BASES,
    DEFAULT_USAGE,
    MEDIUMS,
    USAGES,
    find_lessons,
    find_references,
    find_stories,
    render_lesson,
    render_reference,
    render_story,
    save_reference,
    save_story,
)
from ...capabilities.memory.profile import FACETS, add_signal, build_profile
from ...capabilities.memory.store import Layer, MemoryStore, Polarity, Source
from ...harness.tools.provider import (
    PermissionLevel,
    ProviderHealth,
    ToolMeta,
    ToolResult,
    ToolSpec,
)

LIFE_SKILL = "life-experience-library"

FEED_PREFIXES = ("/feed", "/投喂")


def feed_instruction(arg: str) -> str:
    """/投喂 <链接|路径|片名|文字> [喜欢哪里] → 发给模型的一句话指令。"""
    body = (arg or "").strip()
    return (
        "【审美投喂】我把看过的一个内容给你，请按「投喂流程」处理：\n"
        f"{body}\n\n"
        "先看清它（抖音链接 / 本地视频用 fetch_douyin 或 view_video，图片用 view_image，"
        "其他网页用 web_fetch，文字直接读；只给了片名就凭你知道的和查到的资料，并说明没看到原片），"
        "拆解它好（或不好）在哪 —— 要具体到能复用的做法，然后调 save_aesthetic_ref 存下来。"
        "我没说喜欢哪里的话，先给出你的拆解，再问我一句最打动我的是哪一点。"
    )


class CreativeFunctions:
    name = "creative"
    namespaced = False
    disclosure = "full"

    def __init__(self, store: MemoryStore, mem_agent: Any = None, skills: Any = None) -> None:
        self.store = store
        self.mem_agent = mem_agent
        self.skills = skills  # SkillHub，可选：推荐人生体验库的参考篇
        self._specs = {
            "creative_context": ToolSpec(
                name="creative_context",
                summary="聊创意前取齐：用户口味、用户讲过的经历、创作心得、数据复盘、人生体验库参考",
                permission=PermissionLevel.READ,
                description=(
                    "用户在想点子、聊方向、问「怎么更好 / 有没有更有意思的」时先调一次。"
                    "经历按使用级别标注：可直接写进作品 / 只借情绪和细节 / 只用于理解用户 —— "
                    "必须照级别用。返回里的口味是默认倾向，用户这次说的优先。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "topic": {
                            "type": "string",
                            "description": "在聊的点子或题材，一句话（如「外卖骑手的悬疑短剧」）",
                        }
                    },
                    "required": ["topic"],
                },
                max_result_chars=6000,
            ),
            "record_taste": ToolSpec(
                name="record_taste",
                summary="记一条用户的创作口味信号（跨项目的风格 / 剧本偏好）",
                permission=PermissionLevel.WRITE,
                description=(
                    "用户透露了**跨项目**的口味时调：在几版里挑了某一版并说了原因、"
                    "把你的稿子改成某种样子、或直接说「我喜欢 / 我讨厌……」。"
                    "只关这一个项目的要求（本剧 12 集）不要记。"
                    "推测来的信号要在不同项目 / 不同天里出现 3 次才生效；"
                    "用户亲口说的偏好 stated=true，一次就生效。别为了凑数重复记同一句。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "facet": {"type": "string", "enum": list(FACETS)},
                        "content": {
                            "type": "string",
                            "description": "一句话口味，如「结局偏爱留白，不说破」",
                        },
                        "polarity": {
                            "type": "string",
                            "enum": ["positive", "negative"],
                            "description": "positive=用户要的，negative=用户不要的",
                        },
                        "quote": {"type": "string", "description": "用户的原话片段"},
                        "stated": {
                            "type": "boolean",
                            "description": "是不是用户亲口说的偏好（不是你从选择里推出来的）",
                        },
                    },
                    "required": ["facet", "content"],
                },
            ),
            "save_life_story": ToolSpec(
                name="save_life_story",
                summary="把用户讲的真实经历存进经历库（每次都会当场问用户同意）",
                permission=PermissionLevel.EXTERNAL,
                description=(
                    "用户讲了自己的经历、你问过要不要记下来以后写东西时用，用户说可以再调。"
                    "人名换成称谓（我妈、前同事），不记身份证号、住址、电话这类信息。"
                    "usage 按用户的意思填：direct=可以直接写进作品；inspire=只借情绪和细节"
                    "（默认）；private=只用来理解用户，不写进作品。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string", "description": "一两句话概括这段经历"},
                        "details": {
                            "type": "string",
                            "description": "只有亲历者才知道的具体细节（声音、物件、钱、时间）",
                        },
                        "emotion": {"type": "string", "description": "当时和现在的感受"},
                        "life_stage": {
                            "type": "string",
                            "description": "发生在人生哪个阶段，如「大学」「刚工作」「当妈后」",
                        },
                        "usage": {"type": "string", "enum": list(USAGES)},
                        "tags": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["summary"],
                },
            ),
        }

        self._specs["save_aesthetic_ref"] = ToolSpec(
            name="save_aesthetic_ref",
            summary="把用户投喂的作品存成审美样本，并把可复用的做法记成口味信号",
            permission=PermissionLevel.WRITE,
            description=(
                "用户给你看过的作品（/投喂，或说「这个片我很喜欢」并附链接 / 文件 / 片名 / 文字）"
                "时，先用现有工具看清内容再调它。拆解按作品挑相关的维度写："
                + "、".join(AESTHETIC_DIMENSIONS)
                + "。不要写空话（「画面很美」），要写成能复用的做法"
                "（「冷白顶光 + 大量留白，人物只占画面三分之一」）。"
                "takeaways 是这部作品里**用户在意的、可以带到别的作品里**的做法，每条一个口味维度；"
                "用户自己说出的点 from_user=true。不喜欢的作品同样存（liked=false），"
                "它的 takeaways 写成用户不要的做法（polarity=negative）。"
                "只存拆解和一两句短引用，不要把原作全文 / 台词整段抄进来。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "作品名或一句话指代"},
                    "medium": {"type": "string", "enum": list(MEDIUMS)},
                    "source": {"type": "string", "description": "链接、本地路径或出处"},
                    "liked": {"type": "boolean", "description": "用户喜欢它吗，默认 true"},
                    "why": {"type": "string", "description": "一句话：它好（或不好）在哪"},
                    "analysis": {
                        "type": "string",
                        "description": "分维度的拆解，每行「维度：具体做法」",
                    },
                    "basis": {
                        "type": "string",
                        "enum": list(BASES),
                        "description": "media=看过画面/声音；text=读过原文；knowledge=只凭资料",
                    },
                    "user_comment": {"type": "string", "description": "用户自己的原话"},
                    "takeaways": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "facet": {"type": "string", "enum": list(FACETS)},
                                "content": {"type": "string"},
                                "polarity": {"type": "string", "enum": ["positive", "negative"]},
                                "from_user": {"type": "boolean"},
                            },
                            "required": ["facet", "content"],
                        },
                    },
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "medium", "why", "analysis"],
            },
        )

    # ---------- 提权：经历是隐私，每次都要人点头 ----------

    def permission_for(
        self, tool: str, args: dict[str, Any]
    ) -> tuple[PermissionLevel, str] | None:
        if tool != "save_life_story":
            return None
        usage = str(args.get("usage") or DEFAULT_USAGE)
        rule = USAGES.get(usage, USAGES[DEFAULT_USAGE])
        summary = str(args.get("summary") or "")[:60]
        return (
            PermissionLevel.EXTERNAL,
            f"把你的这段经历存进本地经历库：「{summary}」（{rule}）。"
            "以后聊创意时会用到；随时可以 /经历 查看、/忘掉 删除",
        )

    # ---------- ToolProvider ----------

    async def list_tools(self) -> list[ToolMeta]:
        return [s.meta(self.name) for s in self._specs.values()]

    async def get_schema(self, tool: str) -> dict[str, Any]:
        return self._specs[tool].to_openai(tool)

    async def health(self) -> ProviderHealth:
        p = build_profile(self.store)
        detail = f"口味 {len(p.active)} 条生效 / {len(p.watching)} 条观察中"
        return ProviderHealth(ok=True, detail=detail)

    async def invoke(self, tool: str, args: dict[str, Any]) -> ToolResult:
        started = time.perf_counter()
        try:
            r = await getattr(self, f"_fn_{tool}")(**args)
        except (ValueError, KeyError) as e:
            r = ToolResult(ok=False, error=str(e))
        except Exception as e:  # noqa: BLE001
            r = ToolResult(ok=False, error=f"{type(e).__name__}: {e}")
        r.duration_ms = int((time.perf_counter() - started) * 1000)
        return r

    # ---------- 实现 ----------

    async def _fn_creative_context(self, topic: str) -> ToolResult:
        topic = (topic or "").strip()
        parts: list[str] = []

        profile = build_profile(self.store)
        if profile.active:
            parts.append(profile.pin_text())
        if profile.watching:
            parts.append(
                "## 还在观察的口味（证据不够，别当成定论；可以顺口确认一句）\n"
                + "\n".join(f"- {m.content}（{m.facet}）" for m in profile.watching[:5])
            )

        stories = find_stories(self.store, topic)
        if stories:
            parts.append(
                "## 用户讲过的经历（严格按括号里的级别用；用到时告诉用户「这来自你讲过的……」）\n"
                + "\n".join(render_story(m) for m in stories)
            )

        refs = find_references(self.store, topic)
        if refs:
            parts.append(
                "## 用户投喂过的作品（他的审美样本；借做法，不抄作品）\n"
                + "\n".join(render_reference(m, full=True) for m in refs)
            )

        lessons = find_lessons(self.store, topic)
        if lessons:
            parts.append("## 以往的创作心得\n" + "\n".join(render_lesson(m) for m in lessons))

        data = [
            m for m in self.store.all(layer=Layer.ACCOUNT)
            if not m.kind and m.source is Source.DATA and m.origin_ref.startswith("metrics:")
        ]
        if data:
            parts.append(
                "## 发布数据复盘（已发布作品的真实表现）\n"
                + "\n".join(f"- {m.content}" for m in data[-5:])
            )

        refs = self._life_refs()
        if refs:
            parts.append(
                f"## 人生体验库（{LIFE_SKILL}）\n"
                "要往深里挖人物和细节时按需读："
                f'load_skill_reference(skill="{LIFE_SKILL}", name=...)，可选：' + "、".join(refs)
            )

        parts.append(
            "## 怎么用\n"
            "先接住用户的想法，再拓展：人物处在什么人生阶段、在付出什么代价；"
            "给一个只有亲历者才知道的细节；找出说的与做的之间的矛盾。"
            "给 2–3 个方向，其中一个刻意偏离上面的口味并说明为什么值得试。"
            + ("" if stories else "用户还没讲过经历：这次对话可以问一个和题材相关的经历问题，"
                                   "只问一个。")
        )
        return ToolResult(content="\n\n".join(parts))

    def _life_refs(self) -> list[str]:
        if self.skills is None:
            return []
        try:
            skill = next((s for s in self.skills.available if s.name == LIFE_SKILL), None)
        except Exception:  # noqa: BLE001
            return []
        if skill is None:
            return []
        return [r.name for r in skill.references if "/" not in r.name][:12]

    async def _fn_record_taste(
        self,
        facet: str,
        content: str,
        polarity: str = "positive",
        quote: str = "",
        stated: bool = False,
    ) -> ToolResult:
        if self.mem_agent is None:
            return ToolResult(ok=False, error="记忆代理没开，记不了口味")
        m = self.mem_agent.record_taste(
            facet, content, polarity=polarity, quote=quote, stated=bool(stated)
        )
        if m is None:
            return ToolResult(ok=False, error="内容太短，没记")
        from ...capabilities.memory.profile import ACTIVE_MIN_EVIDENCE, is_active, net_evidence

        if is_active(m):
            state = "已生效"
        else:
            state = (
                f"观察中（净依据 {net_evidence(m):g}/{ACTIVE_MIN_EVIDENCE}，"
                f"来自 {len(set(m.sessions))} 个处境）"
            )
        return ToolResult(content=f"记下口味信号：{m.content}（{m.facet} · {state}）`{m.id}`")

    async def _fn_save_life_story(
        self,
        summary: str,
        details: str = "",
        emotion: str = "",
        life_stage: str = "",
        usage: str = DEFAULT_USAGE,
        tags: list[str] | None = None,
    ) -> ToolResult:
        m = save_story(
            self.store,
            summary=summary,
            details=details,
            emotion=emotion,
            life_stage=life_stage,
            usage=usage,
            tags=tags,
        )
        return ToolResult(
            content=f"已存进经历库（{USAGES.get(m.usage, '')}）`{m.id}`。"
            "用户可以 /经历 查看、/忘掉 删除。"
        )

    async def _fn_save_aesthetic_ref(
        self,
        title: str,
        medium: str,
        why: str,
        analysis: str,
        source: str = "",
        liked: bool = True,
        basis: str = "media",
        user_comment: str = "",
        takeaways: list[dict[str, Any]] | None = None,
        tags: list[str] | None = None,
    ) -> ToolResult:
        ref = save_reference(
            self.store,
            title=title,
            medium=medium,
            why=why,
            analysis=analysis,
            source=source,
            liked=liked is not False,
            user_comment=user_comment,
            basis=basis,
            tags=tags,
        )
        # 每部作品算一个独立处境：三部作品都有的做法才会自动成为口味；用户亲口说的点一次生效
        learned: list[str] = []
        newly: list[str] = []
        for t in (takeaways or [])[:6]:
            if not isinstance(t, dict):
                continue
            default = "positive" if liked is not False else "negative"
            pol = Polarity.NEGATIVE if str(t.get("polarity") or default) == "negative" else (
                Polarity.POSITIVE
            )
            res = add_signal(
                self.store,
                facet=str(t.get("facet") or ""),
                content=str(t.get("content") or ""),
                polarity=pol,
                origin_ref=f"ref:{ref.id}",
                session=f"ref:{ref.id}",
                quote=user_comment[:60],
                source=Source.HUMAN if t.get("from_user") else Source.INFERRED,
            )
            if res is None:
                continue
            learned.append(f"{res.memory.facet}·{res.memory.content}")
            if res.became_active:
                newly.append(res.memory.content)
                cb = getattr(self.mem_agent, "on_taste_active", None)
                if cb is not None:
                    try:
                        cb(res.memory)
                    except Exception:  # noqa: BLE001
                        pass
        lines = [f"已存进审美样本 `{ref.id}`：{ref.content}"]
        if learned:
            lines.append("记下的做法：" + "；".join(learned))
        if newly:
            lines.append("这些已在多部作品里出现，成为你的口味：" + "；".join(newly))
        lines.append("用户可以 /审美 查看全部样本和已形成的口味。")
        return ToolResult(content="\n".join(lines))
