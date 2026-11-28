"""GoodCase 视频题材库：来源完整、不自动注册、只在视频产线出现、目录与原文路径对得上。"""

import hashlib
import json
import re
from pathlib import Path

import pytest

from aigc_agent.capabilities.skill_hub import SkillHub, load_skills
from aigc_agent.capabilities.skill_hub.functions import SkillFunctions
from aigc_agent.domain.lines import get_line

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
NAME = "goodcase-video-library"
BUNDLE = SKILLS / NAME


@pytest.fixture
def library():
    hub = SkillHub(SKILLS)
    hub.load()
    skill = next(s for s in hub.available if s.name == NAME)
    return hub, skill, SkillFunctions(hub)


def test_sources_match_manifest_and_stay_inactive(library):
    _, skill, _ = library
    manifest = json.loads((BUNDLE / "source-manifest.json").read_text(encoding="utf-8"))
    assert manifest["source_skill_count"] == len(manifest["skills"]) == 72
    assert sum(s["variant"] == "category" for s in manifest["skills"]) == 21
    source = BUNDLE / "references/source"
    actual = {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()}
    assert actual == {f["path"] for f in manifest["files"]}
    assert "LICENSE" in actual
    for entry in manifest["files"]:
        data = (source / entry["path"]).read_bytes()
        assert len(data) == entry["bytes"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["path"]
    registered = {s.name for s in load_skills(SKILLS)}
    for original in manifest["skills"]:
        assert original["directory"] not in registered
        assert skill.reference(original["reference"]) is not None
        assert skill.reference(original["evidence"]) is not None
        assert skill.reference_is_source(original["reference"])


def test_catalog_covers_every_source_directory(library):
    _, skill, _ = library
    assert skill.tokens <= 5000
    assert len(skill.reference_index()) < 1500
    catalog = skill.reference("catalog").read()
    source = BUNDLE / "references/source"
    dirs = {p.name for p in source.iterdir() if p.is_dir()}
    categories = {d for d in dirs if "-by-" not in d}
    rows = set(re.findall(r"^\| ([a-z0-9-]+) \|", catalog, re.M))
    assert rows == categories
    for variant in dirs - categories:
        base, suffix = variant.split("-by-")
        assert f"`-by-{suffix}`" in catalog, variant
        assert base in categories
    assert not skill.reference_is_source("catalog")
    assert not skill.reference_is_source("runtime-adaptation")


@pytest.mark.parametrize("line,expected", [
    ("drama", True), ("douyin", True), ("ad", True),
    ("design", False), ("ecommerce", False),
])
def test_library_only_on_video_lines(library, line, expected):
    hub, _, _ = library
    assert (NAME in {s.name for s in hub.candidates(get_line(line).content_type)}) is expected


async def test_evidence_loads_with_source_boundary(library):
    _, _, fns = library
    result = await fns.invoke(
        "load_skill_reference",
        {"skill": NAME, "name": "source/horror-suspense-short/references/cases"},
    )
    assert result.ok and "[来源资料：" in result.content
    assert "Creator:" in result.content
    guide = await fns.invoke("load_skill_reference", {"skill": NAME, "name": "catalog"})
    assert guide.ok and "[来源资料：" not in guide.content
