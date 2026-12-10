"""Final-year project (PFE) workspace backed by the personal knowledge base.

Every saved PFE subject becomes a verified knowledge entry so the retrieval
pipeline can ground live and preparation answers in the candidate's real
project details.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from ai import prompts
from ai.grok_service import GrokService
from core.exceptions import AIError, ValidationError
from models.entities import KnowledgeEntry, utc_now_iso
from services.knowledge_service import KnowledgeService

PFE_CATEGORY = "academic_projects"
PFE_TAG = "PFE"


def _split_items(value: object) -> list[str]:
    if isinstance(value, str):
        raw_items: Iterable[str] = re.split(r"[,;\n]+", value)
    elif isinstance(value, (list, tuple, set)):
        raw_items = (str(item) for item in value)
    else:
        raw_items = ()
    items: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        text = " ".join(str(raw).split()).strip(" .;,")
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        items.append(text[:80])
    return items


def _text(value: object, limit: int = 4000) -> str:
    return str(value or "").strip()[:limit]


@dataclass(slots=True)
class PfeProject:
    entry_id: str
    title: str
    tools: list[str] = field(default_factory=list)
    company: str = ""
    year: str = ""
    context: str = ""
    role: str = ""
    results: str = ""
    content: str = ""
    analysis: str = ""
    analysis_at: str = ""
    created_at: str = ""
    updated_at: str = ""

    @property
    def tools_text(self) -> str:
        return ", ".join(self.tools)

    @classmethod
    def from_entry(cls, entry: KnowledgeEntry) -> "PfeProject":
        meta = entry.meta if isinstance(entry.meta, dict) else {}
        raw_title = str(meta.get("project_title") or entry.title)
        for prefix in ("PFE — ", "PFE - ", "PFE: "):
            if raw_title.startswith(prefix):
                raw_title = raw_title[len(prefix) :]
                break
        return cls(
            entry_id=entry.id,
            title=raw_title.strip(),
            tools=_split_items(meta.get("tools")),
            company=_text(meta.get("company"), 200),
            year=_text(meta.get("year"), 40),
            context=_text(meta.get("context"), 6000),
            role=_text(meta.get("role"), 6000),
            results=_text(meta.get("results"), 6000),
            content=entry.content,
            analysis=_text(meta.get("analysis"), 20000),
            analysis_at=_text(meta.get("analysis_at"), 40),
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )


class PfeService:
    """CRUD and AI analysis for the candidate's PFE subjects."""

    def __init__(self, knowledge: KnowledgeService, ai: GrokService) -> None:
        self._knowledge = knowledge
        self._ai = ai

    def list_projects(self) -> list[PfeProject]:
        entries = self._knowledge.list_entries(PFE_CATEGORY)
        return [
            PfeProject.from_entry(entry)
            for entry in entries
            if isinstance(entry.meta, dict) and entry.meta.get("pfe") is True
        ]

    def get_project(self, entry_id: str) -> PfeProject | None:
        entry = self._knowledge.get_entry(entry_id)
        if entry is None or not (isinstance(entry.meta, dict) and entry.meta.get("pfe")):
            return None
        return PfeProject.from_entry(entry)

    def count(self) -> int:
        return len(self.list_projects())

    def save_project(
        self,
        *,
        title: str,
        tools: object,
        context: str = "",
        role: str = "",
        results: str = "",
        company: str = "",
        year: str = "",
        entry_id: str | None = None,
    ) -> PfeProject:
        clean_title = _text(title, 240)
        if not clean_title:
            raise ValidationError("A PFE title is required.")
        tool_items = _split_items(tools)
        if not tool_items:
            raise ValidationError("Add at least one tool or technology.")
        clean_context = _text(context, 6000)
        clean_role = _text(role, 6000)
        clean_results = _text(results, 6000)
        clean_company = _text(company, 200)
        clean_year = _text(year, 40)

        lines = [f"Final-year project (PFE): {clean_title}"]
        if clean_company:
            lines.append(f"Company / institution: {clean_company}")
        if clean_year:
            lines.append(f"Academic year: {clean_year}")
        lines.append("Required tools and technologies: " + ", ".join(tool_items))
        if clean_context:
            lines.append(f"Context and objectives:\n{clean_context}")
        if clean_role:
            lines.append(f"My role and tasks:\n{clean_role}")
        if clean_results:
            lines.append(f"Results and deliverables:\n{clean_results}")
        content = "\n\n".join(lines)

        entry_title = (
            clean_title
            if clean_title.casefold().startswith("pfe")
            else f"PFE — {clean_title}"
        )
        tags = [PFE_TAG, "Final year project", *tool_items[:10]]
        meta = {
            "pfe": True,
            "verified": True,
            "project_title": clean_title,
            "tools": tool_items,
            "company": clean_company,
            "year": clean_year,
            "context": clean_context,
            "role": clean_role,
            "results": clean_results,
        }

        if entry_id:
            existing = self._knowledge.get_entry(entry_id)
            if existing is None or not (
                isinstance(existing.meta, dict) and existing.meta.get("pfe")
            ):
                raise ValidationError("This PFE project no longer exists.")
            updated = self._knowledge.update_entry(
                entry_id,
                category=PFE_CATEGORY,
                title=entry_title,
                content=content,
                tags=tags,
                allow_duplicate=True,
                meta=meta,
            )
            return PfeProject.from_entry(updated)

        entry = self._knowledge.create_entry(
            category=PFE_CATEGORY,
            title=entry_title,
            content=content,
            tags=tags,
            allow_duplicate=True,
            meta=meta,
        )
        return PfeProject.from_entry(entry)

    def delete_project(self, entry_id: str) -> bool:
        project = self.get_project(entry_id)
        if project is None:
            return False
        return self._knowledge.delete_entry(entry_id)

    async def analyze_project(
        self, entry_id: str, language: str = "fr"
    ) -> PfeProject:
        entry = self._knowledge.get_entry(entry_id)
        if entry is None or not (
            isinstance(entry.meta, dict) and entry.meta.get("pfe")
        ):
            raise ValidationError("This PFE project no longer exists.")
        project = PfeProject.from_entry(entry)
        text = (
            await self._ai.generate(
                prompts.pfe_analysis_messages(project.content, language),
                temperature=0.4,
            )
        ).strip()
        if not text:
            raise AIError("The AI returned an empty PFE analysis.")
        meta = dict(entry.meta)
        meta["analysis"] = text
        meta["analysis_at"] = utc_now_iso()
        meta["analysis_language"] = language
        self._knowledge.set_entry_meta(entry_id, meta)
        refreshed = self._knowledge.get_entry(entry_id)
        return PfeProject.from_entry(refreshed or entry)
