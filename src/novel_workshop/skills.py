"""小说家技能：某一体裁的写作方法与约束，在起草前进入主笔的上下文。

一个技能就是一个目录，里面一份 ``SKILL.md``：开头是 name 与 description 两行
元信息，之后是分节的方法与约束。技能只谈方法，不含任何作品的情节与原文。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .errors import BookError
from .resources import skills_dir

FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.S)


@dataclass(frozen=True)
class Skill:
    key: str
    name: str  # 正文一级标题给出的中文名
    description: str
    path: Path
    body: str

    def render(self) -> str:
        return self.body.strip()


def _parse(text: str, path: Path) -> Skill:
    match = FRONT_MATTER_RE.match(text)
    meta: Dict[str, str] = {}
    body = text
    if match:
        for line in match.group(1).splitlines():
            key, sep, value = line.partition(":")
            if sep:
                meta[key.strip()] = value.strip()
        body = text[match.end():]
    title = re.search(r"^#\s+(.+?)\s*$", body, re.M)
    return Skill(
        key=meta.get("name", path.parent.name),
        name=title.group(1) if title else path.parent.name,
        description=meta.get("description", ""),
        path=path,
        body=body,
    )


def list_skills(home: Optional[Path] = None) -> List[Skill]:
    directory = home or skills_dir()
    skills = []
    for path in sorted(directory.glob("*/SKILL.md")):
        skills.append(_parse(path.read_text(encoding="utf-8"), path))
    if not skills:
        raise BookError(f"{directory} 下没有技能（每个技能是一个含 SKILL.md 的目录）")
    return skills


def load_skill(key: str, home: Optional[Path] = None) -> Skill:
    path = (home or skills_dir()) / key / "SKILL.md"
    if not path.is_file():
        known = ", ".join(skill.key for skill in list_skills(home))
        raise BookError(f"没有名为「{key}」的技能；现有技能：{known}")
    return _parse(path.read_text(encoding="utf-8"), path)
