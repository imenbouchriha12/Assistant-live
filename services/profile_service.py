"""Candidate profile: persisted fields, verification and knowledge sync."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from config.initial_profile import INITIAL_PROFILE
from models.entities import KnowledgeEntry
from services.knowledge_service import KnowledgeService
from services.settings_service import AppSettings

logger = logging.getLogger(__name__)

PROFILE_FIELDS = (
    "full_name",
    "headline",
    "location",
    "portfolio_url",
    "github_url",
    "skills",
    "education",
    "experience",
    "summary",
)

COMPLETION_FIELDS = (
    "full_name",
    "headline",
    "location",
    "cv",
    "portfolio_url",
    "github_url",
    "skills",
    "education",
    "experience",
)

# field -> (knowledge category, entry title, tags)
_KNOWLEDGE_SYNC = {
    "skills": ("technical_skills", "Technical skills", ("Skills", "Profile")),
    "education": ("education", "Education & training", ("Education", "Profile")),
    "experience": (
        "professional_projects",
        "Professional experience",
        ("Experience", "Profile"),
    ),
    "summary": (
        "personal_introduction",
        "Professional summary",
        ("Introduction", "Profile"),
    ),
}

_IMPORT_CATEGORIES = {
    "skills": ("technical_skills",),
    "education": ("education",),
    "experience": (
        "professional_projects",
        "internships",
        "academic_projects",
    ),
    "summary": ("personal_introduction",),
}


@dataclass(slots=True)
class ProfileImportResult:
    updated: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


class ProfileService:
    """Single source of truth for the candidate profile card."""

    def __init__(self, settings: AppSettings, knowledge: KnowledgeService) -> None:
        self._settings = settings
        self._knowledge = knowledge

    # -- reading -----------------------------------------------------------
    def get(self) -> dict[str, str]:
        values = {
            field: self._settings.get_str(f"profile.{field}", "")
            for field in PROFILE_FIELDS
        }
        values["cv_name"] = self._settings.get_str("profile.cv_name", "")
        values["cv_path"] = self._settings.get_str("profile.cv_path", "")
        return values

    def verification(self) -> dict[str, bool]:
        raw = self._settings.get("profile.verified", {}) or {}
        if not isinstance(raw, dict):
            raw = {}
        values = self.get()
        return {
            field: bool(raw.get(field, False))
            for field in PROFILE_FIELDS
            if (values.get(field) or "").strip()
        }

    def verified_values(self) -> dict[str, str]:
        values = self.get()
        verified = self.verification()
        return {
            field: (values.get(field) or "").strip()
            for field in PROFILE_FIELDS
            if verified.get(field) and (values.get(field) or "").strip()
        }

    def verified_count(self) -> int:
        return len(self.verified_values())

    def verified_block(self) -> str:
        values = self.verified_values()
        labels = (
            ("full_name", "Name"),
            ("headline", "Headline"),
            ("location", "Location"),
            ("skills", "Skills"),
            ("education", "Education"),
            ("experience", "Experience"),
            ("summary", "Professional summary"),
            ("portfolio_url", "Portfolio"),
            ("github_url", "GitHub"),
        )
        return "\n".join(
            f"{label}: {values[field]}"
            for field, label in labels
            if values.get(field)
        )

    def sources(self) -> dict[str, str]:
        raw = self._settings.get("profile.sources", {}) or {}
        if not isinstance(raw, dict):
            return {}
        return {
            field: str(raw.get(field) or "")
            for field in PROFILE_FIELDS
            if raw.get(field)
        }

    def completion(self) -> int:
        values = self.get()
        filled = 0
        for field in COMPLETION_FIELDS:
            if field == "cv":
                if values.get("cv_name") or values.get("cv_path"):
                    filled += 1
            elif values.get(field, "").strip():
                filled += 1
        return round(100 * filled / len(COMPLETION_FIELDS))

    def missing_fields(self) -> list[str]:
        values = self.get()
        missing: list[str] = []
        for field in COMPLETION_FIELDS:
            if field == "cv":
                if not (values.get("cv_name") or values.get("cv_path")):
                    missing.append(field)
            elif not values.get(field, "").strip():
                missing.append(field)
        return missing

    def has_cv(self) -> bool:
        return bool(
            self._settings.get_str("profile.cv_name", "")
            or self._settings.get_str("profile.cv_path", "")
        )

    # -- writing -----------------------------------------------------------
    def ensure_initial_profile(self) -> bool:
        """Seed the onboarding brief once, as unverified suggestions."""
        if self._settings.get_bool("profile.initial_seeded", False):
            return False
        values = self.get()
        if any((values.get(field) or "").strip() for field in PROFILE_FIELDS):
            self._settings.set("profile.initial_seeded", True)
            return False
        updates = {
            f"profile.{field}": INITIAL_PROFILE.get(field, "").strip()
            for field in PROFILE_FIELDS
        }
        updates["profile.verified"] = {field: False for field in PROFILE_FIELDS}
        updates["profile.initial_seeded"] = True
        self._settings.update(updates)
        self._sync_knowledge()
        logger.info("Seeded the starter interview profile (unverified)")
        return True

    def save(
        self,
        values: dict[str, str],
        verified: dict[str, bool] | None = None,
    ) -> int:
        before_values = self.get()
        before_verified = self.verification()
        updates = {
            f"profile.{field}": (values.get(field) or "").strip()
            for field in PROFILE_FIELDS
            if field in values
        }
        if updates:
            self._settings.update(updates)
        current_values = self.get()
        flags: dict[str, bool] = {}
        for field in PROFILE_FIELDS:
            content = (current_values.get(field) or "").strip()
            if not content:
                flags[field] = False
            elif verified is not None and field in values:
                flags[field] = bool(verified.get(field, False))
            else:
                changed = content != (before_values.get(field) or "").strip()
                flags[field] = bool(before_verified.get(field)) and not changed
        self._settings.set("profile.verified", flags)
        self._sync_knowledge()
        return self.completion()

    def set_cv(self, path: str, name: str) -> None:
        self._settings.update(
            {"profile.cv_path": str(path or ""), "profile.cv_name": name or ""}
        )

    def apply_import(
        self,
        entries: Iterable[KnowledgeEntry],
        *,
        source_label: str,
        source_url: str = "",
        link_field: str = "",
    ) -> ProfileImportResult:
        """Merge imported facts as suggestions without touching verified fields."""
        entries = list(entries)
        values = self.get()
        verified = self.verification()
        sources = self.sources()
        candidates: dict[str, str] = {}
        for target, categories in _IMPORT_CATEGORIES.items():
            if target == "summary":
                matches = [
                    entry.content.strip()
                    for entry in entries
                    if entry.category in categories and entry.content.strip()
                ]
                if matches:
                    candidates[target] = matches[0]
                continue
            texts: list[str] = []
            seen: set[str] = set()
            for entry in entries:
                if entry.category not in categories:
                    continue
                text = entry.content.strip()
                if not text or text in seen:
                    continue
                seen.add(text)
                texts.append(text)
            if texts:
                candidates[target] = "\n\n".join(texts)
        if link_field in PROFILE_FIELDS and source_url:
            candidates[link_field] = source_url

        updated: list[str] = []
        kept: list[str] = []
        flags = dict(verified)
        field_updates: dict[str, Any] = {}
        for field, suggestion in candidates.items():
            suggestion = suggestion.strip()
            if not suggestion:
                continue
            current = (values.get(field) or "").strip()
            if verified.get(field) and current:
                kept.append(field)
                continue
            suggestion = self._merge_suggestion(field, current, suggestion)
            if current == suggestion and field not in updated:
                continue
            field_updates[f"profile.{field}"] = suggestion
            flags[field] = False
            sources[field] = source_label
            updated.append(field)
        if field_updates:
            field_updates["profile.verified"] = {
                field: bool(flags.get(field, False)) for field in PROFILE_FIELDS
            }
            field_updates["profile.sources"] = sources
            self._settings.update(field_updates)
            logger.info(
                "Profile updated from %s: %s", source_label, ", ".join(updated)
            )
        return ProfileImportResult(updated=updated, kept=kept)

    @staticmethod
    def _merge_suggestion(field: str, current: str, suggestion: str) -> str:
        """Keep existing unverified details and append imported evidence."""
        if not current:
            return suggestion
        if field == "skills":
            items: list[str] = []
            seen: set[str] = set()
            for raw in re.split(r"[\n,;]+", f"{current}\n{suggestion}"):
                item = raw.strip()
                key = item.casefold()
                if item and key not in seen:
                    seen.add(key)
                    items.append(item)
            return "\n".join(items)
        if field in {"education", "experience"}:
            if suggestion.casefold() in current.casefold():
                return current
            return f"{current}\n\n{suggestion}"
        return suggestion

    def _sync_knowledge(self) -> None:
        tracked: dict[str, Any] = self._settings.get("profile.entry_ids", {}) or {}
        if not isinstance(tracked, dict):
            tracked = {}
        values = self.get()
        verified = self.verification()
        changed = False
        try:
            for field, (category, title, tags) in _KNOWLEDGE_SYNC.items():
                content = (values.get(field) or "").strip()
                entry_id = str(tracked.get(field) or "")
                if not content:
                    if entry_id:
                        self._knowledge.delete_entry(entry_id)
                        tracked.pop(field, None)
                        changed = True
                    continue
                verified_flag = bool(verified.get(field, False))
                meta = {"profile_field": field, "verified": verified_flag}
                existing = self._knowledge.get_entry(entry_id) if entry_id else None
                if existing is None:
                    entry = self._knowledge.create_entry(
                        category=category,
                        title=title,
                        content=content,
                        tags=list(tags),
                        allow_duplicate=True,
                        meta=meta,
                    )
                    tracked[field] = entry.id
                    changed = True
                    continue
                if (
                    existing.content != content
                    or existing.category != category
                    or list(existing.tags) != list(tags)
                ):
                    self._knowledge.update_entry(
                        entry_id,
                        category=category,
                        title=existing.title,
                        content=content,
                        tags=list(tags),
                        allow_duplicate=True,
                    )
                    changed = True
                if existing.meta != meta:
                    self._knowledge.set_entry_verified(
                        entry_id, verified_flag, meta=meta
                    )
        except Exception:  # noqa: BLE001 - profile must still save
            logger.exception("Could not synchronise profile with knowledge base")
        finally:
            if changed:
                self._settings.set("profile.entry_ids", tracked)
