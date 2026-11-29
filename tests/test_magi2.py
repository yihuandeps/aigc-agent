"""MAGI-2 适配（2026-11-28 用户定：短剧 / 抖音 / 广告优先用 magi-2）。

对照 APIMart 文档钉住会直接 HTTP 400 或静默出错的几处：
  · 只出 1080p —— 老默认值 480p / 720p 要换成 1080p 送
  · 时长 4–30 整数 —— 小数取整、太短抬到 4、太长截到 30
  · 参考图只走 image_urls，且必须带 omni_reference_task_type=reference（否则被当首尾帧）
  · 分类上限：图 10 / 视频 5 / 音频 5
  · generate_audio 每次都带（原生出声）
以及默认锁按产线、短剧报价按 1080p、分镜规则要求写声音。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from aigc_agent.app import Agent
from aigc_agent.domain.drama.prompts import SHOTS_SOUND_RULES
from aigc_agent.domain.generators.catalog import MediaCatalog
from aigc_agent.harness.model.media import MediaKind
from tests.test_media_batch import SlowProvider, _fns

CATALOG = MediaCatalog.load(Path(__file__).resolve().parents[1] / "config" / "media_models.yaml")
REF = "https://cdn.example.com/hero.png"


def test_目录里的magi2():
    m = CATALOG.get(MediaKind.VIDEO, "magi-2")
    assert m is not None
    assert m.resolutions == ["1080p"]
    assert (m.min_duration, m.max_duration) == (4, 30)
    assert (m.max_ref_images, m.max_ref_videos, m.max_ref_audios) == (10, 5, 5)
    assert m.image_field == "image_urls" and m.image_alias == ""
    assert m.ref_params == {"omni_reference_task_type": "reference"}
    assert m.extra_params == {"generate_audio": True}
    assert CATALOG.video_preferred == "magi-2"
    assert set(CATALOG.video_preferred_lines) == {"drama", "douyin", "ad"}
    assert CATALOG.drama["video_model"] == "magi-2"


async def _gen(tmp_path: Path, **args):
    p = SlowProvider(delay=0)
    fns = _fns(tmp_path, p)
    fns.video_lock = "magi-2"
    r = await fns.invoke("gen_video", {"prompt": "雨夜，骑手停在楼下", **args})
    return r, (p.params[-1] if p.params else None)


async def test_分辨率换成1080p_时长取整并夹在4到30(tmp_path: Path):
    r, sent = await _gen(tmp_path, resolution="720p", duration=2)
    assert r.ok, r.error
    assert sent["resolution"] == "1080p" and sent["duration"] == 4
    assert "只出 1080p" in r.content
    _, sent = await _gen(tmp_path / "b", duration=40)
    assert sent["duration"] == 30
    _, sent = await _gen(tmp_path / "c")
    assert sent["resolution"] == "1080p" and sent.get("duration") is None  # 不传按默认 5 秒


async def test_参考图只走image_urls并标成参考模式(tmp_path: Path):
    r, sent = await _gen(tmp_path, image_urls=[REF, REF.replace("hero", "scene")])
    assert r.ok, r.error
    assert sent["image_urls"] == [REF, REF.replace("hero", "scene")]
    assert "image" not in sent, "magi-2 不送 image 字段那一份"
    assert sent["omni_reference_task_type"] == "reference"
    assert sent["generate_audio"] is True


async def test_纯文生视频不带参考模式字段但照样出声(tmp_path: Path):
    _, sent = await _gen(tmp_path)
    assert "omni_reference_task_type" not in sent
    assert sent["generate_audio"] is True


async def test_参考图超过10张提交前拦下(tmp_path: Path):
    many = [f"https://cdn.example.com/{i}.png" for i in range(11)]
    r, sent = await _gen(tmp_path, image_urls=many)
    assert not r.ok and "上限 10" in r.error and sent is None
    assert r.meta.get("charged") is False


async def test_其他模型行为不变(tmp_path: Path):
    p = SlowProvider(delay=0)
    fns = _fns(tmp_path, p)
    fns.video_lock = "seedance-2.0"
    r = await fns.invoke("gen_video", {"prompt": "x", "image_urls": [REF], "resolution": "720p",
                                       "duration": 8})
    assert r.ok, r.error
    sent = p.params[-1]
    assert sent["image"] == [REF] and sent["image_urls"] == [REF]
    assert sent["resolution"] == "720p" and sent["duration"] == 8
    assert "omni_reference_task_type" not in sent and "generate_audio" not in sent


def _agent(line: str = "") -> SimpleNamespace:
    a = SimpleNamespace(content_line=line, catalog=CATALOG)
    a._default_lock = lambda kind: Agent._default_lock(a, kind)
    return a


def test_默认锁按产线_短剧抖音广告与不限定用magi2():
    for line in ("", "drama", "douyin", "ad"):
        assert _agent(line)._default_lock("video") == "magi-2", line
    assert _agent("design")._default_lock("video") == ""
    assert _agent("ecommerce")._default_lock("video") == ""
    assert _agent("drama")._default_lock("image") == CATALOG.drama["image_model"]


def test_短剧按模型唯一分辨率报价():
    from aigc_agent.domain.functions.drama import DramaFunctions

    fns = SimpleNamespace(catalog=CATALOG, video_model="magi-2")
    assert DramaFunctions.video_res.fget(fns) == "1080p"
    fns.video_model = "seedance-2.0"
    assert DramaFunctions.video_res.fget(fns) == "720p"


def test_分镜规则要求写声音():
    from aigc_agent.domain.drama.options import DramaOptions
    from aigc_agent.domain.drama.prompts import shots_system

    assert "声音：" in SHOTS_SOUND_RULES
    assert SHOTS_SOUND_RULES in shots_system(DramaOptions())
