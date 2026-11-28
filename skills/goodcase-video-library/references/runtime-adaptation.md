# 运行适配：原工作流 → 本项目工具

上游 skill 是给通用 Agent 写的，下面把它要求的动作对到本项目实际有的工具。

## 原文步骤的对应

| 原文要求 | 本项目做法 |
|---|---|
| Read `references/cases.md` | `load_skill_reference(skill="goodcase-video-library", name="source/<目录>/references/cases")`；长文件按 `offset` 往下读 |
| Inspect the anchor's finished media | 案例卡里的 `finished media` 是 `media.goodcase.ai` 上的 mp4：`view_video(source=<链接>, question=<要核对的结构特征>)`，默认 8 帧够看节奏和构图；要听对白/音效加 `transcribe=true`（多一次转写费）。只看海报用 `view_image(source=<poster 链接>, detail="low")` |
| 看不了成片 | 网络不通或链接失效时明说，结果标「基于提示词」，不声称视觉对齐 |
| Reference images / source video | 用户的图先 `host_file` 拿链接，再进 `gen_video` / `gen_videos` 的 `image` 参数；短剧角色图走 `drama_use_local_ref` |
| Produce the artifact | 只要提示词：`save_draft` 保存。要成片：按当前产线出片（短剧 `drama_shots` → `drama_render_shots`；短视频/广告走对应产线），不另起流程 |
| Compare with the anchor | 成片出来后 `view_video` 看自己的片子，对照「保留」清单逐条核对 |
| Captions / on-screen text | 提示词里排除字幕与 logo，文字用 `overlay_text` 后期叠 |

不要把案例的成片下载成本项目资产（`fetch_media_url` 会登记成授权未知的资产）；只看，不用。

## 在线查最新案例（可选）

本地证据是 2026-11-27 的快照。用户要「最新的」「更多同类案例」时，可以用 GoodCase 公开接口查（无需 key，匿名每小时约 60 次）：

```text
web_fetch(url="https://goodcase.ai/api/public/cases?category=video&form=text-to-video&q=<关键词>&take=5&locale=zh-CN")
web_fetch(url="https://goodcase.ai/api/public/cases/<slug>?locale=zh-CN")
```

- `form` 可选 text-to-video（文生视频）、ref-to-video（参考图/视频生成）、code-generated-video。
- 传 `q` 时结果按相关度排；要按热度就别传 `q`。
- 只把接口返回的内容当作案例；展示提示词时保留 `creator` 和 `sourceUrl`。
- `referencesInputImage=true` 表示该提示词需要配输入图才能复现。
- `evidenceLevel` 为 L2 才有独立复测；`stabilityScore=0` 表示待复测，不是不稳定。
- 网站页面本身有防爬验证，`web_fetch` 抓 `goodcase.ai/cases/...` 页面会失败，用上面的 API。

## 模型差异

案例多用 Seedance 2.x，也有 Kling、Veo、Sora、Hailuo 等。迁到当前配置的视频模型时：

- 时间码分镜、负面清单、一致性段落这些**结构**可以照搬；
- 时长上限、是否支持音频/对白、参考图张数按 `list_media_models` 查到的当前模型规格调整，超出的镜头数合并或拆成多段；
- 不因为案例用了某个模型就切换模型。
