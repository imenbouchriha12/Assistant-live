"""Heuristic organisation of imported text into interview knowledge entries.

The extractor never invents content: it only splits, labels and copies text that
is actually present in the source. Recognised section headings (English, French
and Arabic) map to the fixed knowledge categories; Q/A documents are split into
question/answer pairs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from config.constants import KNOWLEDGE_CATEGORIES, QUESTION_CATEGORIES

MAX_TITLE_CHARS = 120
MAX_ENTRY_CHARS = 20000
MAX_ENTRIES = 80

_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "personal_introduction": (
        "personal introduction",
        "introduction",
        "profile",
        "summary",
        "about me",
        "presentation",
        "contact",
        "résumé",
        "resume",
        "présentation",
        "نبذة",
        "مقدمة",
        "ملف شخصي",
    ),
    "education": (
        "education",
        "academic background",
        "formation",
        "diploma",
        "degree",
        "studies",
        "certification",
        "certifications",
        "award",
        "awards",
        "études",
        "diplôme",
        "certificat",
        "التعليم",
        "الدراسة",
        "الشهادات",
    ),
    "internships": (
        "internship",
        "internships",
        "stage",
        "stages",
        "trainee",
        "volunteer",
        "bénévolat",
        "تدريب",
        "التدريبات",
        "تطوع",
    ),
    "technical_skills": (
        "technical skills",
        "skills",
        "competencies",
        "technologies",
        "tech stack",
        "tools",
        "languages",
        "compétences",
        "compétences techniques",
        "outils",
        "langues",
        "المهارات",
        "المهارات التقنية",
        "التقنيات",
    ),
    "academic_projects": (
        "academic projects",
        "university projects",
        "school projects",
        "projets académiques",
        "projets universitaires",
        "projets scolaires",
        "مشاريع أكاديمية",
        "مشاريع جامعية",
    ),
    "professional_projects": (
        "professional experience",
        "work experience",
        "experience",
        "employment",
        "professional projects",
        "projects",
        "portfolio",
        "réalisations",
        "expérience",
        "expérience professionnelle",
        "projets",
        "projets professionnels",
        "الخبرة",
        "الخبرة المهنية",
        "المشاريع",
        "المشاريع المهنية",
    ),
    "ai_ml": (
        "artificial intelligence",
        "machine learning",
        "deep learning",
        "data science",
        "computer vision",
        "nlp",
        "ai",
        "ml",
        "intelligence artificielle",
        "apprentissage automatique",
        "الذكاء الاصطناعي",
        "تعلم الآلة",
    ),
    "software_engineering": (
        "software engineering",
        "software architecture",
        "engineering practices",
        "clean code",
        "génie logiciel",
        "architecture logicielle",
        "هندسة البرمجيات",
    ),
    "motivation": (
        "motivation",
        "career objective",
        "career goals",
        "objective",
        "aspirations",
        "objectif",
        "objectifs",
        "motivations",
        "الدافع",
        "الأهداف المهنية",
        "الطموحات",
    ),
    "hr_questions": (
        "hr questions",
        "human resources",
        "behavioural questions",
        "behavioral questions",
        "questions rh",
        "ressources humaines",
        "questions comportementales",
        "أسئلة الموارد البشرية",
        "أسئلة سلوكية",
    ),
    "technical_questions": (
        "technical questions",
        "interview questions",
        "coding questions",
        "questions techniques",
        "questions d'entretien",
        "أسئلة تقنية",
        "أسئلة المقابلة",
    ),
}

_HEADING_MATCHES = [
    (category, keyword)
    for category, keywords in _CATEGORY_KEYWORDS.items()
    for keyword in keywords
]
_HEADING_MATCHES.sort(key=lambda item: len(item[1]), reverse=True)

_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_QA_QUESTION = re.compile(
    r"^\s*(?:Q(?:uestion)?\s*\d*\s*[:.\-–)]|س(?:ؤال)?\s*\d*\s*[:.\-–)])\s*(.+?)\s*$",
    re.IGNORECASE,
)
_QA_ANSWER = re.compile(
    r"^\s*(?:A(?:nswer)?\s*\d*\s*[:.\-–)]|R[ée]ponse\s*\d*\s*[:.\-–)]"
    r"|ج(?:واب)?\s*\d*\s*[:.\-–)])\s*(.*)$",
    re.IGNORECASE,
)
_QA_TAG = re.compile(r"\[(?:tags?|étiquettes?)\s*:\s*([^\]]+)\]", re.IGNORECASE)
_WHITESPACE = re.compile(r"[ \t\u00a0]+")

_QA_FILE_KEYWORDS = (
    "q&a",
    "qa",
    "questions",
    "question",
    "interview questions",
    "entretien",
    "hr",
    "rh",
    "behavioral",
    "behavioural",
    "أسئلة",
    "مقابلة",
)
_HR_KEYWORDS = (
    "human resources",
    "hr",
    "rh",
    "behavioral",
    "behavioural",
    "comportement",
    "ressources humaines",
    "موارد بشرية",
    "سلوكية",
)


@dataclass(slots=True)
class ExtractedEntry:
    category: str
    title: str
    content: str
    kind: str = "fact"
    tags: list[str] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class _Section:
    title: str
    category: str
    lines: list[str]


def _collapse(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WHITESPACE.sub(" ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _truncate(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _clean_heading(line: str) -> tuple[str, bool]:
    raw = line.strip()
    markdown = bool(_MD_HEADING.match(raw))
    if markdown:
        raw = _MD_HEADING.match(raw).group(1)  # type: ignore[union-attr]
    raw = raw.strip().strip(" :—–-•\t")
    return raw, markdown


def _category_for_heading(heading: str) -> str | None:
    text = heading.casefold().strip()
    if not text:
        return None
    words = text.split()
    if len(words) > 10 or len(text) > 80:
        return None
    normalized = re.sub(r"[^\w\s&']", " ", text, flags=re.UNICODE)
    normalized = _WHITESPACE.sub(" ", normalized).strip()
    sentence_like = text.endswith((".", ",", ";")) or len(words) > 6
    for category, keyword in _HEADING_MATCHES:
        key = keyword.casefold()
        if normalized == key:
            return category
        if sentence_like:
            continue
        if normalized.startswith(f"{key} ") or normalized.endswith(f" {key}"):
            return category
        if re.search(rf"\b{re.escape(key)}\b", normalized):
            return category
    return None


def _as_heading(line: str) -> tuple[str, str | None] | None:
    title, markdown = _clean_heading(line)
    if not title:
        return None
    if len(title) > 80 or len(title.split()) > 12:
        return None
    category = _category_for_heading(title)
    if category:
        return title, category
    if markdown:
        return title, None
    return None


def _split_sections(text: str, default_category: str) -> tuple[list[str], list[_Section]]:
    preamble: list[str] = []
    sections: list[_Section] = []
    current: _Section | None = None
    for line in text.splitlines():
        heading = _as_heading(line)
        if heading is not None:
            title, category = heading
            if current is not None:
                sections.append(current)
            current = _Section(
                title=title,
                category=category or default_category,
                lines=[],
            )
            continue
        if current is None:
            preamble.append(line)
        else:
            current.lines.append(line)
    if current is not None:
        sections.append(current)
    return preamble, sections


def _extract_tags(text: str) -> tuple[str, list[str]]:
    tags: list[str] = []

    def replace(match: re.Match[str]) -> str:
        for raw in match.group(1).split(","):
            tag = raw.strip()[:40]
            if tag:
                tags.append(tag)
        return ""

    match = _QA_TAG.search(text)
    if match:
        text = _QA_TAG.sub(replace, text, count=1)
    return text, tags


def extract_qa_pairs(text: str) -> list[tuple[str, str, list[str]]]:
    """Parse ``Q:/A:`` style blocks (English, French and Arabic markers)."""
    pairs: list[tuple[str, str, list[str]]] = []
    question: str | None = None
    answer_lines: list[str] = []

    def finish() -> None:
        nonlocal question, answer_lines
        if question is None:
            return
        answer = _collapse("\n".join(answer_lines))
        if answer:
            cleaned_answer, tags = _extract_tags(answer)
            cleaned_question, question_tags = _extract_tags(question)
            pairs.append(
                (
                    _truncate(cleaned_question, 300),
                    _truncate(cleaned_answer, MAX_ENTRY_CHARS),
                    tags + [tag for tag in question_tags if tag not in tags],
                )
            )
        question = None
        answer_lines = []

    for line in text.splitlines():
        q_match = _QA_QUESTION.match(line)
        if q_match:
            finish()
            question = q_match.group(1).strip()
            continue
        a_match = _QA_ANSWER.match(line)
        if a_match and question is not None:
            if a_match.group(1).strip():
                answer_lines.append(a_match.group(1).strip())
            continue
        if question is not None:
            heading = _as_heading(line)
            if heading is not None and answer_lines:
                finish()
                continue
            answer_lines.append(line)
    finish()
    return pairs


def looks_like_qa_file(filename: str) -> bool:
    name = (filename or "").casefold()
    return any(keyword in name for keyword in _QA_FILE_KEYWORDS)


def _qa_category(filename: str, text: str, default_category: str) -> str:
    if default_category in QUESTION_CATEGORIES:
        return default_category
    haystack = f"{filename}\n{text[:1500]}".casefold()
    if any(keyword in haystack for keyword in _HR_KEYWORDS):
        return "hr_questions"
    return "technical_questions"


def guess_category(filename: str) -> str:
    """Best-effort default category from a filename."""
    name = (filename or "").casefold()
    rules = (
        (("hr", "rh", "behavioral", "behavioural", "ressources humaines"), "hr_questions"),
        (("question", "interview", "entretien", "q&a", "qa"), "technical_questions"),
        (("internship", "stage", "trainee"), "internships"),
        (("education", "formation", "academic", "certification", "diploma"), "education"),
        (("skill", "competence", "compétence"), "technical_skills"),
        (("machine learning", "ai", "ml", "data science"), "ai_ml"),
        (("project", "projet", "portfolio", "github"), "professional_projects"),
        (("cv", "resume", "résumé", "curriculum"), "personal_introduction"),
    )
    for keywords, category in rules:
        if any(keyword in name for keyword in keywords):
            return category
    return "personal_introduction"


def _first_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        title, _markdown = _clean_heading(line)
        if title:
            return _truncate(title, MAX_TITLE_CHARS)
    return _truncate(fallback, MAX_TITLE_CHARS)


def _section_content(lines: list[str]) -> str:
    return _truncate(_collapse("\n".join(lines)), MAX_ENTRY_CHARS)


def _qa_entries(
    pairs: list[tuple[str, str, list[str]]], category: str, filename: str
) -> list[ExtractedEntry]:
    entries: list[ExtractedEntry] = []
    for question, answer, tags in pairs[:MAX_ENTRIES]:
        if not question or not answer:
            continue
        entries.append(
            ExtractedEntry(
                category=category,
                title=_truncate(question, MAX_TITLE_CHARS),
                content=answer,
                kind="qa",
                tags=tags[:12],
                meta={"source": filename} if filename else {},
            )
        )
    return entries


def extract_entries(
    text: str,
    *,
    filename: str = "",
    default_category: str = "personal_introduction",
) -> list[ExtractedEntry]:
    """Split source text into category-tagged knowledge entries."""
    if default_category not in KNOWLEDGE_CATEGORIES:
        default_category = "personal_introduction"
    text = _collapse(text)
    if not text:
        return []

    preamble_lines, sections = _split_sections(text, default_category)
    preamble_text = _section_content(preamble_lines)
    has_headings = bool(sections)

    pairs = extract_qa_pairs(text)
    if pairs and (len(pairs) >= 2 or looks_like_qa_file(filename) or not has_headings):
        category = _qa_category(filename, text, default_category)
        qa_entries = _qa_entries(pairs, category, filename)
        if qa_entries:
            return qa_entries[:MAX_ENTRIES]

    entries: list[ExtractedEntry] = []
    if preamble_text:
        entries.append(
            ExtractedEntry(
                category=default_category,
                title=_first_title(preamble_text, filename or "Imported note"),
                content=preamble_text,
                meta={"section": "preamble"} if filename else {},
            )
        )

    for section in sections:
        content = _section_content(section.lines)
        if not content:
            continue
        category = section.category if section.category in KNOWLEDGE_CATEGORIES else default_category
        if category in QUESTION_CATEGORIES:
            section_pairs = extract_qa_pairs(content)
            if section_pairs:
                entries.extend(_qa_entries(section_pairs, category, filename))
                continue
        entries.append(
            ExtractedEntry(
                category=category,
                title=_truncate(section.title, MAX_TITLE_CHARS),
                content=content,
                meta={"section": section.title},
            )
        )
        if len(entries) >= MAX_ENTRIES:
            break

    if not entries:
        entries.append(
            ExtractedEntry(
                category=default_category,
                title=_first_title(text, filename or "Imported note"),
                content=_truncate(text, MAX_ENTRY_CHARS),
            )
        )

    return entries[:MAX_ENTRIES]
