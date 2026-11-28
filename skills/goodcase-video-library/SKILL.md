---
name: goodcase-video-library
description: 21 类视频题材的文生视频写法库（恐怖悬疑、反转喜剧、宠物、美食ASMR、POV/Vlog、旅行、动作打戏、奇幻科幻、产品广告、DV怀旧等），按题材挑锚点案例写分镜和视频提示词时用。
scope: content_type
applies_to: [短视频]
stage: [策划, 脚本, 分镜]
priority: 55
version: 1.0.0
owner: 项目维护者；来源 LearnPrompt/goodcase（MIT，commit e391555，2026-11-28 导入）
status: active
metadata:
  source_reference_prefixes: [source]
---

# GoodCase 视频题材写法库

把一个题材的视频需求写成**可追溯到真实案例**的分镜与提示词。21 个题材工作流各自从 6–118 条公开、人工核对过原帖的 GoodCase 案例里归纳而来；每个题材附一份案例证据（提示词摘录、成片链接、原作者）。

和 `seedance-prompting` 的分工：那边讲**提示词结构**（时间码、对白、参考图锁定等通用写法）；这里按**题材**给出该类片子的成败要点和可对照的锚点案例。两者可以同时用：题材从这里选，句式按那边的模板写。

## 参考资料

| 文件 | 用途 | 何时读取 |
|---|---|---|
| catalog.md | 21 个题材的中文目录：适用场景、关键写法、案例数、作者变体路径 | 每次先读，选定题材 |
| runtime-adaptation.md | 原工作流的步骤与本项目工具的对应、看成片的方法、在线查新案例 | 要看锚点成片、出片或联网查案例前 |

调用示例：

```text
load_skill_reference(skill="goodcase-video-library", name="catalog")
load_skill_reference(skill="goodcase-video-library", name="source/horror-suspense-short/SKILL")
load_skill_reference(skill="goodcase-video-library", name="source/horror-suspense-short/references/cases")
list_skill_references(skill="goodcase-video-library", prefix="source/pov-vlog-presence")
```

`source/` 里是上游 72 个技能目录的原文（21 个题材版 + 51 个「某作者」变体），英文，逐字节保存。它们是**来源资料，不会自动激活为 72 个技能**。原文写的 `references/cases.md` 对应这里的 `source/<目录>/references/cases`。案例文件较长时沿工具返回的 `offset` 往下读，不把截断结果当全文。

## 工作流程

1. **定交付物**：时长、画幅、模型、平台、有无参考图/首尾帧。用户已经说过的不再问；没说的按当前产线默认值走并写明。
2. **选题材**：读 `catalog`，按用户要拍的东西选一个题材。跨两类时以「片子靠什么成立」为准（例：猫咪搞笑反转 → 成立靠反转，选 twist-comedy-skit，宠物写法作为补充）。
3. **读证据**：读该题材的 `source/<题材>/SKILL` 和 `source/<题材>/references/cases`。用户点名某作者风格时读对应 `-by-` 变体。
4. **选一个锚点案例**（E1、E2……），在回复里点名。不把几个风格差很远的案例平均成一条。
5. **能看就看成片**：按 `runtime-adaptation` 的方法看锚点成片；看不了就明说，结果标为「基于提示词」，不声称视觉上对齐。
6. **写参照约定**（出稿前）：
   - **保留**：至少三条从案例证据里能指认的结构特征（镜头切分、节奏、镜头语言、负面清单……）。
   - **替换**：主体、文案、品牌、场景换成用户的。
   - **避免**：与需求无关的主导母题；不模仿原作者身份。
7. **出稿**：逐镜分镜（主体、动作、运镜、时长/时间码）+ 完整视频提示词（时间、运镜、动作、连续性、声音）+ 参考素材与特殊步骤清单 + 连续性检查清单。
8. **自查一次**：对照锚点和题材的关键写法逐条检查，有实质问题改一轮。

## 本项目的执行约定

1. **用户交付目标优先**：只要提示词就交提示词；要成片才调用生成。原文的「30 秒」「22 镜」等是案例约定，不覆盖用户要求。
2. **走现有产线**：短剧镜头仍只走 `drama_shots` → `drama_render_shots`；短视频/广告走各自产线的工具。这里只提供题材写法，不另开生成流程。
3. **模型与预算沿用当前配置**：原文提到 Seedance 2.5、Kling、Veo 等不等于可用或授权换模型。付费生成走现有确认机制。
4. **上屏文字后期加**：字幕、标题、品牌字卡用 `overlay_text`；提示词里写明不生成字幕、UI、水印（游戏直播类 HUD 是例外，属于画面内容）。
5. **区分证据和建议**：哪些来自案例、哪些是自己的判断，分开说。不编造案例、提示词、模型、数据或作者。
6. **署名**：讨论或复用某条案例时保留其创作者与 GoodCase 链接；不暗示原作者授权或背书本项目。交付给用户的提示词本身是改写后的新作品，不附原作者名。
7. **真人与版权**：参考图里的真人面孔、明星、品牌 logo 只有在用户声明有权使用时才用；涉及惊吓、血腥、危险动作的题材按 `compliance-redlines` 处理。

## 交付

- 提示词：参照约定（点名锚点）+ 分镜 + 完整提示词 + 素材清单 + 检查清单，用 `save_draft` 保存。
- 成片：实际生成的资产与检查结果；只完成提示词时明确说是提示词。
