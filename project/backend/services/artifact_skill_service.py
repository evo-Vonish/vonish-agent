"""Read-only access to bundled production and research skills."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = PROJECT_ROOT / "skill" / "Agent文档精美" / "improved-skills"
RESEARCH_ROOT = PROJECT_ROOT / "docs"

# docx/xlsx/pptx skill manuals are RETIRED — those formats now have native Artifact
# Engines (generate_document / generate_workbook / generate_presentation via the
# doc / sheet / deck modes). The old bundled manuals referenced a C#/OpenXML-SDK
# toolchain + CLIs that never existed in this repo and actively misled the agent.
# Only pdf still routes through read_artifact_skill.
FORMAT_SKILLS = {"pdf"}
RESEARCH_SKILLS: dict[str, dict[str, Any]] = {
    "deep-research-swarm": {
        "title": "Deep Research Swarm",
        "base": RESEARCH_ROOT / "deep-research-swarm",
        "default_files": ["SKILL.md"],
        "allowed_files": ["SKILL.md"],
        "summary": "Search planning, fuzzy expansion, evidence control, gap detection, and synthesis workflow.",
    },
    "report-writing": {
        "title": "Report Writing",
        "base": RESEARCH_ROOT / "report-writing",
        "default_files": ["SKILL.md", "outline.md", "content.md", "citation.md", "review.md", "docx-format.md"],
        "allowed_files": [
            "SKILL.md",
            "outline.md",
            "content.md",
            "citation.md",
            "review.md",
            "docx-format.md",
            "styles/academic.md",
            "styles/consulting.md",
            "styles/industry-research.md",
            "styles/policy-brief.md",
            "styles/popular.md",
            "styles/task-brief.md",
            "styles/technical.md",
            "styles/_template.md",
        ],
        "summary": "Outline, citation, drafting, review, style, and DOCX-oriented report production guidance.",
    },
    "research-advisor": {
        "title": "Research Advisor",
        "base": RESEARCH_ROOT / "research-advisor",
        "default_files": ["SKILL.md"],
        "allowed_files": [
            "SKILL.md",
            "references/01-intuition-pumps.md",
            "references/02-risk-assessment.md",
            "references/03-optimization-function.md",
            "references/04-parameter-strategy.md",
            "references/05-decision-tree.md",
            "references/06-adversity-planning.md",
            "references/07-problem-inversion.md",
            "references/08-integration-synthesis.md",
            "references/09-meta-framework.md",
        ],
        "summary": "Research system review, risk assessment, decision trees, inversion, and synthesis evaluation.",
    },
}
SHARED_FILES = {
    "ARTIFACT_PLAN.md",
    "CONTEXT_RECALL.md",
    "PRIORITY_SYSTEM.md",
    "VISUAL_REVIEW.md",
    "skill.json",
}
FORMAT_FILES = {
    "SKILL.md",
    "procedure.yaml",
    "validators.yaml",
    "recovery.yaml",
    "design_tokens.yaml",
}


@dataclass(frozen=True)
class SkillFile:
    name: str
    path: str
    chars: int
    content: str


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _safe_file_name(name: str) -> str:
    cleaned = str(name or "").replace("\\", "/").split("/")[-1].strip()
    if not cleaned:
        raise ValueError("file name is required")
    return cleaned


def _safe_relative_name(name: str) -> str:
    cleaned = str(name or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or ".." in cleaned.split("/"):
        raise ValueError("safe relative file name is required")
    return cleaned


def available_artifact_skills() -> dict[str, Any]:
    skills: dict[str, Any] = {}
    for skill in sorted(FORMAT_SKILLS):
        base = ROOT / skill
        files = [name for name in sorted(FORMAT_FILES) if (base / name).is_file()]
        skills[skill] = {
            "name": skill,
            "path": str(base),
            "available_files": files,
            "missing_files": [name for name in sorted(FORMAT_FILES) if name not in files],
        }
    shared_base = ROOT / "shared"
    research_skills: dict[str, Any] = {}
    for name, meta in sorted(RESEARCH_SKILLS.items()):
        base = Path(meta["base"])
        allowed = list(meta["allowed_files"])
        available = [item for item in allowed if (base / item).is_file()]
        research_skills[name] = {
            "name": name,
            "title": meta["title"],
            "path": str(base),
            "summary": meta["summary"],
            "available_files": available,
            "missing_files": [item for item in allowed if item not in available],
            "default_files": list(meta["default_files"]),
        }

    return {
        "success": True,
        "root": str(ROOT),
        "research_root": str(RESEARCH_ROOT),
        "skills": skills,
        "research_skills": research_skills,
        "shared": {
            "path": str(shared_base),
            "available_files": [name for name in sorted(SHARED_FILES) if (shared_base / name).is_file()],
            "missing_files": [name for name in sorted(SHARED_FILES) if not (shared_base / name).is_file()],
        },
    }


def read_artifact_skill(
    skill: str,
    files: list[str] | None = None,
    include_shared: bool = True,
) -> dict[str, Any]:
    normalized = str(skill or "").strip().lower()
    if normalized in RESEARCH_SKILLS:
        return read_research_skill(skill=normalized, files=files)

    _RETIRED = {
        "docx": ("doc", "generate_document", "python-docx"),
        "xlsx": ("sheet", "generate_workbook", "openpyxl"),
        "pptx": ("deck", "generate_presentation", "python-pptx"),
    }
    if normalized in _RETIRED:
        mode_id, tool, lib = _RETIRED[normalized]
        return {
            "success": False,
            "deprecated": True,
            "error": (
                f"The bundled {normalized} skill manual is RETIRED (it referenced C#/CLI tooling that does "
                f"not exist in this repo). VonishAgent now has a native {normalized.upper()} Artifact Engine: "
                f"load the '{mode_id}' mode with load_mode, then use {tool} (call its list_*_options first). "
                f"Never hand-write {lib} in ipython for {normalized} deliverables."
            ),
        }

    if normalized not in FORMAT_SKILLS:
        return {
            "success": False,
            "error": (
                f"Unknown skill: {skill}. Allowed artifact skills: {', '.join(sorted(FORMAT_SKILLS))}; "
                f"research skills: {', '.join(sorted(RESEARCH_SKILLS))}"
            ),
        }

    requested = files or ["SKILL.md", "procedure.yaml", "validators.yaml", "design_tokens.yaml"]
    requested = [_safe_file_name(name) for name in requested]
    allowed = set(FORMAT_FILES)
    blocked = [name for name in requested if name not in allowed]
    if blocked:
        return {
            "success": False,
            "error": f"Unsupported skill files: {', '.join(blocked)}. Allowed: {', '.join(sorted(allowed))}",
        }

    base = ROOT / normalized
    read_files: list[SkillFile] = []
    missing: list[str] = []
    for name in requested:
        path = (base / name).resolve()
        if not str(path).startswith(str(base.resolve())) or not path.is_file():
            missing.append(name)
            continue
        content = _read_text(path)
        read_files.append(SkillFile(name=name, path=str(path), chars=len(content), content=content))

    shared_read: list[SkillFile] = []
    if include_shared:
        shared_base = ROOT / "shared"
        for name in ["ARTIFACT_PLAN.md", "PRIORITY_SYSTEM.md", "VISUAL_REVIEW.md", "CONTEXT_RECALL.md"]:
            path = (shared_base / name).resolve()
            if not str(path).startswith(str(shared_base.resolve())) or not path.is_file():
                missing.append(f"shared/{name}")
                continue
            content = _read_text(path)
            shared_read.append(SkillFile(name=f"shared/{name}", path=str(path), chars=len(content), content=content))

    all_files = read_files + shared_read
    content = "\n\n".join(
        f"--- BEGIN {item.name} ---\n{item.content}\n--- END {item.name} ---"
        for item in all_files
    )
    return {
        "success": bool(read_files),
        "skill_result": True,
        "skill_family": "artifact",
        "artifact_skill": True,
        "skill": normalized,
        "files_read": [
            {"name": item.name, "path": item.path, "chars": item.chars}
            for item in all_files
        ],
        "missing_files": missing,
        "content": content,
        "model_guidance": (
            f"You have read the {normalized.upper()} artifact skill. Follow its procedure, "
            "P0/P1 validation gates, visual review, and context recall checkpoints before delivery."
        ),
        "display": {
            "title": f"Read {normalized.upper()} artifact skill",
            "summary": f"Loaded {len(all_files)} skill/reference files for {normalized.upper()} generation.",
            "hide_raw_content": True,
            "family": "artifact",
        },
    }


def read_research_skill(
    skill: str,
    files: list[str] | None = None,
) -> dict[str, Any]:
    normalized = str(skill or "").strip().lower()
    meta = RESEARCH_SKILLS.get(normalized)
    if not meta:
        return {
            "success": False,
            "error": f"Unknown research skill: {skill}. Allowed: {', '.join(sorted(RESEARCH_SKILLS))}",
        }

    base = Path(meta["base"]).resolve()
    requested = files or list(meta["default_files"])
    requested = [_safe_relative_name(name) for name in requested]
    allowed = set(meta["allowed_files"])
    blocked = [name for name in requested if name not in allowed]
    if blocked:
        return {
            "success": False,
            "error": f"Unsupported research skill files: {', '.join(blocked)}. Allowed: {', '.join(sorted(allowed))}",
        }

    read_files: list[SkillFile] = []
    missing: list[str] = []
    for name in requested:
        path = (base / name).resolve()
        if not str(path).startswith(str(base)) or not path.is_file():
            missing.append(name)
            continue
        content = _read_text(path)
        read_files.append(SkillFile(name=name, path=str(path), chars=len(content), content=content))

    content = "\n\n".join(
        f"--- BEGIN {item.name} ---\n{item.content}\n--- END {item.name} ---"
        for item in read_files
    )
    title = str(meta["title"])
    return {
        "success": bool(read_files),
        "skill_result": True,
        "skill_family": "research",
        "research_skill": True,
        # Keep this true for older UI/context sanitizers that know only artifact_skill.
        "artifact_skill": True,
        "skill": normalized,
        "files_read": [
            {"name": item.name, "path": item.path, "chars": item.chars}
            for item in read_files
        ],
        "missing_files": missing,
        "content": content,
        "model_guidance": (
            f"You have read the {title} research skill. Use it as workflow guidance only: "
            "plan search intent, gather evidence with research/search tools, manage failures, "
            "then hand off to report/artifact tools when a file deliverable is required. "
            "Browser tools are auxiliary only: use them for rendered/interactive pages, DOM/screenshot "
            "verification, forms, downloads, or explicit live-page inspection; do not make browser work mandatory."
        ),
        "display": {
            "title": f"Read {title} skill",
            "summary": f"Loaded {len(read_files)} research skill/reference files. {meta['summary']}",
            "hide_raw_content": True,
            "family": "research",
        },
    }
