"""Intelligent interview question detection, classification and answering.

The engine turns finalized (or debounced partial) interview speech into a
complete, cleaned question, classifies its topic, resolves short follow-ups
against the previous question, suppresses repeats, and produces a grounded
answer. Prepared answers and cached answers skip the model entirely.

GUI-independent: callers hand in transcribed text and receive dataclasses.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from ai.grok_service import GrokService
from models.entities import KnowledgeEntry, Message, RetrievedChunk
from services.knowledge_service import KnowledgeService
from services.qa_memory_service import InterviewMemoryService, QAMatch
from transcription.question_detector import (
    is_complete_question,
    normalize,
    question_tail,
)
from transcription.segmenting import clean_text, split_sentences

if TYPE_CHECKING:
    from services.profile_service import ProfileService

logger = logging.getLogger(__name__)

TOPICS = (
    "introduction",
    "background",
    "motivation",
    "internship",
    "ai_ml",
    "architecture",
    "programming",
    "behavioral",
    "projects",
    "availability",
    "technical",
    "hr",
    "general",
)

_TOPIC_KIND = {
    "introduction": "introduction",
    "background": "background",
    "motivation": "motivation",
    "internship": "internship",
    "ai_ml": "ai_ml",
    "architecture": "architecture",
    "programming": "programming",
    "behavioral": "behavioral",
    "projects": "projects",
    "availability": "availability",
    "technical": "technical",
    "hr": "hr",
    "general": "general",
}

_PORTFOLIO_CATEGORIES = frozenset(
    {"professional_projects", "academic_projects", "project_questions"}
)
_PORTFOLIO_SOURCES = frozenset({"github_repo", "portfolio_url", "github_profile"})
# Topic-specific retrieval guarantees the relevant section is present even when
# hashing-embedding similarity ranks a generic CV chunk higher.
_TOPIC_CATEGORIES: dict[str, tuple[str, ...]] = {
    "introduction": ("personal_introduction",),
    "background": ("education", "personal_introduction"),
    "projects": ("professional_projects", "academic_projects", "project_questions"),
    "internship": ("internships", "professional_projects"),
    "technical": ("technical_skills", "software_engineering"),
    "programming": ("technical_skills", "software_engineering"),
    "ai_ml": ("ai_ml", "technical_skills"),
    "motivation": ("motivation", "personal_introduction"),
}
_TARGETED_LIMIT = 3

# Phrases are matched as substrings of the normalized question; tokens are
# matched against whole words. Topics are tested in order, so the most
# specific intent wins ("tell me about yourself" before generic HR).
_TOPIC_RULES: tuple[tuple[str, tuple[str, ...], frozenset[str]], ...] = (
    (
        "background",
        (
            "parlez moi de votre parcours",
            "parlez moi de ton parcours",
            "parle moi de votre parcours",
            "parle moi de ton parcours",
            "parlez moi de votre formation",
            "parle moi de ta formation",
            "parcours scolaire",
            "parcours academique",
            "votre parcours",
            "ton parcours",
            "your educational background",
            "your academic background",
            "walk me through your background",
            "tell me about your education",
            "حدثني عن مسارك",
            "حدثني عن تكوينك",
            "مسارك الدراسي",
        ),
        frozenset(
            {
                "background",
                "parcours",
                "formation",
                "education",
                "educational",
                "diplome",
                "diplomes",
                "degree",
                "degrees",
                "studies",
                "academic",
                "مسار",
                "تكوين",
                "دراسي",
            }
        ),
    ),
    (
        "introduction",
        (
            "tell me about yourself",
            "tell me about your background",
            "introduce yourself",
            "present yourself",
            "walk me through your resume",
            "walk me through your cv",
            "parlez moi de vous",
            "presentez vous",
            "presente toi",
            "parle moi de toi",
            "parlez moi de toi",
            "qui etes vous",
            "حدثني عن نفسك",
            "حدثني عن مسارك",
            "قدم نفسك",
            "عرف بنفسك",
        ),
        frozenset({"background", "resume"}),
    ),
    (
        "motivation",
        (
            "why this company",
            "why our company",
            "why this role",
            "why this position",
            "why this job",
            "why do you want to work",
            "why do you want this",
            "what motivates you",
            "pourquoi cette entreprise",
            "pourquoi notre entreprise",
            "pourquoi ce poste",
            "pourquoi ce role",
            "pourquoi voulez vous",
            "qu est ce qui vous motive",
            "لماذا هذه الشركة",
            "لماذا تريد هذا",
            "لماذا اخترتنا",
            "ما الذي يحفزك",
        ),
        frozenset({"motivation", "motivations"}),
    ),
    (
        "internship",
        (
            "internship experience",
            "experience de stage",
            "خبرة تدريب",
        ),
        frozenset(
            {
                "internship",
                "internships",
                "intern",
                "interns",
                "stage",
                "stages",
                "stagiaire",
                "تدريب",
                "متدرب",
                "متدربة",
            }
        ),
    ),
    (
        "ai_ml",
        (
            "machine learning",
            "deep learning",
            "artificial intelligence",
            "neural network",
            "neural networks",
            "large language model",
            "large language models",
            "model training",
            "apprentissage automatique",
            "intelligence artificielle",
            "apprentissage profond",
            "reseau de neurones",
            "تعلم الآلة",
            "الذكاء الاصطناعي",
            "الشبكات العصبية",
            "التعلم العميق",
        ),
        frozenset(
            {
                "ml",
                "llm",
                "llms",
                "nlp",
                "rag",
                "embedding",
                "embeddings",
                "transformer",
                "transformers",
                "pytorch",
                "tensorflow",
                "sklearn",
                "scikit",
                "xgboost",
            }
        ),
    ),
    (
        "architecture",
        (
            "system design",
            "software architecture",
            "design a system",
            "distributed system",
            "distributed systems",
            "event driven",
            "conception du systeme",
            "architecture logicielle",
            "services micro",
            "الهندسة المعمارية",
            "تصميم النظام",
            "الانظمة الموزعة",
            "الخدمات المصغرة",
        ),
        frozenset(
            {
                "architecture",
                "architect",
                "microservice",
                "microservices",
                "scalability",
                "scalable",
                "distributed",
                "monolith",
                "resilience",
                "fault",
                "conception",
            }
        ),
    ),
    (
        "programming",
        (
            "data structure",
            "data structures",
            "linked list",
            "binary tree",
            "big o",
            "time complexity",
            "space complexity",
            "design pattern",
            "design patterns",
            "object oriented",
            "structure de donnees",
            "complexite algorithmique",
            "programmation orientee objet",
            "هيكلة البيانات",
            "بنية البيانات",
            "تعقيد الخوارزمية",
            "البرمجة الكائنية",
        ),
        frozenset(
            {
                "code",
                "coding",
                "algorithm",
                "algorithms",
                "recursion",
                "recursive",
                "thread",
                "threads",
                "concurrency",
                "async",
                "asynchronous",
                "python",
                "java",
                "javascript",
                "typescript",
                "golang",
                "rust",
                "bug",
                "debug",
                "debugging",
                "compiler",
                "pointer",
                "inheritance",
                "algorithme",
                "algorithmes",
                "programmation",
                "programming",
                "برمجة",
                "خوارزمية",
                "خوارزميات",
            }
        ),
    ),
    (
        "behavioral",
        (
            "tell me about a time",
            "give me an example of a time",
            "racontez moi une fois",
            "parlez moi d une situation",
            "حدثني عن موقف",
        ),
        frozenset(
            {
                "conflict",
                "conflicts",
                "teamwork",
                "team",
                "teams",
                "failure",
                "failed",
                "mistake",
                "mistakes",
                "pressure",
                "deadline",
                "deadlines",
                "leadership",
                "disagree",
                "disagreement",
                "feedback",
                "conflit",
                "conflits",
                "equipe",
                "echec",
                "erreur",
                "erreurs",
                "pression",
                "delai",
                "delais",
                "نزاع",
                "خلاف",
                "فريق",
                "تحدي",
                "فشل",
                "خطأ",
                "ضغط",
                "موعد",
                "قيادة",
            }
        ),
    ),
    (
        "projects",
        (
            "walk me through a project",
            "tell me about a project",
            "tell me about your project",
            "your last project",
            "final year project",
            "graduation project",
            "capstone project",
            "pfe",
            "projet de fin d etudes",
            "projet de fin d etude",
            "soutenance",
            "memoire",
            "parlez moi de votre projet",
            "parlez moi de vos projets",
            "parlez moi de tes projets",
            "parle moi de vos projets",
            "parle moi de tes projets",
            "parlez moi d un projet",
            "votre dernier projet",
            "vos projets",
            "tes projets",
            "حدثني عن مشروع",
            "مشروع التخرج",
            "مشروع نهاية الدراسة",
            "مناقشة المشروع",
            "ناقش مشروع",
        ),
        frozenset(
            {
                "project",
                "projects",
                "project?",
                "projet",
                "projets",
                "portfolio",
                "migration",
                "migrations",
                "built",
                "implemented",
                "delivered",
                "shipped",
                "launched",
                "pfe",
                "soutenance",
                "memoire",
                "capstone",
                "graduation",
                "مشروع",
                "مشاريع",
                "تخرج",
                "تخرجي",
                "مناقشة",
                "هجرة",
                "طورت",
                "انجزت",
            }
        ),
    ),
    (
        "availability",
        (
            "start date",
            "notice period",
            "when can you start",
            "are you available",
            "full time",
            "fulltime",
            "date de debut",
            "preavis",
            "disponibilite",
            "quand pouvez vous commencer",
            "temps plein",
            "تاريخ البدء",
            "فترة الاشعار",
            "متى يمكنك البدء",
            "هل انت متاح",
            "دوام كامل",
        ),
        frozenset(
            {
                "salary",
                "compensation",
                "relocate",
                "relocation",
                "remote",
                "hybrid",
                "onsite",
                "career",
                "availability",
                "available",
                "notice",
                "schedule",
                "salaire",
                "remuneration",
                "carriere",
                "demission",
                "teletravail",
                "الراتب",
                "الاجر",
                "التوفر",
                "متاح",
                "انتقال",
            }
        ),
    ),
    (
        "technical",
        (
            "rest api",
            "design an api",
            "database index",
            "base de donnees",
            "قاعدة البيانات",
        ),
        frozenset(
            {
                "api",
                "apis",
                "database",
                "databases",
                "docker",
                "kubernetes",
                "aws",
                "azure",
                "gcp",
                "cloud",
                "git",
                "http",
                "https",
                "rest",
                "graphql",
                "grpc",
                "cache",
                "caching",
                "redis",
                "kafka",
                "queue",
                "queues",
                "index",
                "indexes",
                "transaction",
                "transactions",
                "deploy",
                "deployment",
                "linux",
                "network",
                "framework",
                "fastapi",
                "django",
                "flask",
                "react",
                "vue",
                "angular",
                "node",
                "spring",
                "testing",
                "observability",
                "monitoring",
            }
        ),
    ),
    (
        "hr",
        (
            "strengths and weaknesses",
            "qualites et defauts",
            "نقاط القوة والضعف",
        ),
        frozenset(
            {
                "strength",
                "strengths",
                "weakness",
                "weaknesses",
                "qualities",
                "qualite",
                "qualites",
                "defaut",
                "defauts",
                "fit",
                "culture",
                "قوة",
                "ضعف",
            }
        ),
    ),
)

_FOLLOW_UP_MARKERS = (
    "why is that",
    "why was that",
    "why do you say that",
    "how so",
    "what about",
    "how about",
    "can you elaborate",
    "could you elaborate",
    "can you clarify",
    "could you clarify",
    "can you give an example",
    "could you give an example",
    "tell me more",
    "anything else",
    "what else",
    "and then",
    "in what way",
    "what do you mean",
    "pourquoi est ce",
    "pourquoi c est",
    "pourquoi cela",
    "comment ca",
    "comment cela",
    "et ensuite",
    "pouvez vous preciser",
    "pourriez vous preciser",
    "pouvez vous developper",
    "pourriez vous developper",
    "donnez un exemple",
    "quoi d autre",
    "dans quel sens",
    "parlez moi plus",
    "لماذا هذا",
    "لماذا ذلك",
    "وكيف",
    "وماذا",
    "ماذا بعد",
    "هل يمكنك التوضيح",
    "اعطني مثال",
    "كيف كان ذلك",
    "والمزيد",
)
_FOLLOW_UP_STARTS = (
    "why",
    "pourquoi",
    "et pourquoi",
    "et comment",
    "لماذا",
    "و",
)
_FOLLOW_UP_PRONOMINAL = (
    "that",
    "this",
    "it",
    "ce",
    "cette",
    "cela",
    "ca",
    "هذا",
    "هذه",
    "ذلك",
    "تلك",
)

_LEADING_FILLERS = re.compile(
    r"^(?:(?:so|and|but|okay|ok|alright|right|well|now|then|also|um+|uh+|erm+|hmm+|"
    r"bon|ben|alors|donc|euh+|voila|voilà|maintenant|ecoutez|écoutez|hein|"
    r"طيب|حسنا|إذا|اذاً|يعني|"
    r"الآن|أيضا|ايضا|ثم)\b[\s,.;:—–\-]*)+",
    re.IGNORECASE | re.UNICODE,
)
_INTERVIEWER_FRAMING = re.compile(
    r"^(?:(?:quick question|just a (?:quick )?question|one more question|last question|"
    r"can i ask(?: you)?|may i ask(?: you)?|let me ask(?: you)?|"
    r"i(?:'d| would) like to ask(?: you)?|just to (?:clarify|understand))"
    r"[\s,.;:—–\-]*|"
    r"(?:petite question|juste une question|une derniere question|"
    r"je peux vous demander|est[- ]?ce que je peux vous demander|"
    r"est[- ]?ce que vous pouvez me dire|pouvez[- ]?vous me dire|"
    r"juste pour clarifier)[\s,.;:—–\-]*|"
    r"(?:سؤال سريع|سؤال اخير|هل يمكنني ان اسالك|هل يمكننى ان اسالك|"
    r"دعني اسالك|فقط للتوضيح)[\s،,.:—–\-]*)",
    re.IGNORECASE | re.UNICODE,
)
_HESITATIONS = re.compile(
    r"\b(?:um+|uh+|erm+|hmm+|euh+|hein)\b,?\s*", re.IGNORECASE | re.UNICODE
)
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([?!.,;:…؟])")
_NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)
_WS = re.compile(r"\s+", re.UNICODE)

_FOLLOW_UP_WINDOW = 240.0


def _ends_with_question(text: str) -> bool:
    return text.rstrip(" \t\n\"'»”’").endswith(("?", "؟"))


def _strip_prefixes(text: str) -> str:
    value = text.strip()
    for _ in range(4):
        before = value
        value = _LEADING_FILLERS.sub("", value, count=1).strip()
        value = _INTERVIEWER_FRAMING.sub("", value, count=1).strip()
        if value == before:
            break
    return value


def clean_question_text(text: str) -> str:
    """Remove fillers, hesitations and interviewer framing around a question."""
    value = _HESITATIONS.sub("", clean_text(text))
    value = _strip_prefixes(value)
    value = _SPACE_BEFORE_PUNCT.sub(r"\1", value).strip(" \t,;:—–-")
    if not value:
        return ""
    if value[0].islower():
        value = value[0].upper() + value[1:]
    return value


def _dedupe_key(text: str) -> str:
    return _WS.sub(" ", _NON_WORD.sub(" ", normalize(text))).strip()


def _phrase_text(text: str) -> str:
    """Hyphen/apostrophe-free form so multilingual phrases match natural speech."""
    return _dedupe_key(text)


def _tokens(text: str) -> set[str]:
    return set(_phrase_text(text).split())


def classify_topic(text: str) -> str:
    """Best-effort topic slug for a question (see :data:`TOPICS`)."""
    normalized = _phrase_text(text)
    if not normalized:
        return "general"
    tokens = set(normalized.split())
    for topic, phrases, words in _TOPIC_RULES:
        if any(phrase in normalized for phrase in phrases):
            return topic
        if tokens & words:
            return topic
    return "general"


def topic_kind(topic: str) -> str:
    return _TOPIC_KIND.get(topic, "general")


@dataclass(frozen=True, slots=True)
class QuestionAnalysis:
    text: str
    normalized: str
    topic: str = "general"
    is_follow_up: bool = False
    context_question: str = ""
    keywords: tuple[str, ...] = ()
    confidence: float = 0.0

    @property
    def retrieval_text(self) -> str:
        """Query used for retrieval and prompting; includes follow-up context."""
        if self.is_follow_up and self.context_question:
            return f"{self.context_question} {self.text}"
        return self.text


@dataclass(slots=True)
class EngineAnswer:
    content: str
    meta: dict
    cached: bool = False


class QuestionEngine:
    """Detects, classifies, dedupes and answers interview questions."""

    def __init__(
        self,
        knowledge: KnowledgeService,
        memory: InterviewMemoryService,
        ai: GrokService,
        *,
        profile: "ProfileService | None" = None,
        cooldown: float = 20.0,
        refine_window: float = 10.0,
        follow_up_window: float = _FOLLOW_UP_WINDOW,
        cache_size: int = 128,
        cache_ttl: float = 900.0,
    ) -> None:
        self._knowledge = knowledge
        self._memory = memory
        self._ai = ai
        self._profile = profile
        self._cooldown = max(1.0, float(cooldown))
        self._refine_window = max(1.0, float(refine_window))
        self._follow_up_window = max(10.0, float(follow_up_window))
        self._cache_size = max(1, int(cache_size))
        self._cache_ttl = max(0.0, float(cache_ttl))
        self._cache: OrderedDict[tuple[str, str], tuple[float, EngineAnswer]] = (
            OrderedDict()
        )
        self._recent: list[tuple[str, float]] = []
        self._previous: QuestionAnalysis | None = None
        self._previous_at = 0.0

    # -- analysis ----------------------------------------------------------
    def analyze(
        self,
        text: str,
        *,
        partial: bool = False,
        now: float | None = None,
        allow_tail: bool = False,
    ) -> QuestionAnalysis | None:
        """Return the last complete question in ``text`` (None if absent).

        ``partial=True`` is stricter: the text must end with a question mark so
        a half-transcribed sentence cannot trigger an answer. ``allow_tail``
        recovers a question buried in a punctuation-free run-on window built
        from several live STT chunks.
        """
        raw = clean_text(text)
        if not raw:
            return None
        now = time.monotonic() if now is None else now
        sentences = split_sentences(raw) or [raw]
        for sentence in reversed(sentences):
            candidate = clean_question_text(sentence)
            candidate_ends = _ends_with_question(candidate or sentence)
            if partial and not candidate_ends:
                continue
            follow_up = self._detect_follow_up(sentence, candidate_ends, now)
            complete = is_complete_question(candidate) or is_complete_question(sentence)
            if not complete and not follow_up:
                continue
            if follow_up and not complete and not candidate_ends:
                continue

            context_question = self._previous.text if follow_up and self._previous else ""
            topic_text = (
                f"{context_question} {candidate}" if context_question else candidate
            )
            topic = classify_topic(topic_text)
            if follow_up and self._previous and topic == "general":
                topic = self._previous.topic

            question = candidate or sentence
            confidence = 0.98 if candidate_ends and complete else 0.9
            if follow_up and not complete:
                confidence = 0.76
            return QuestionAnalysis(
                text=question,
                normalized=_dedupe_key(question),
                topic=topic,
                is_follow_up=follow_up,
                context_question=context_question,
                keywords=tuple(sorted(_tokens(question))),
                confidence=confidence,
            )
        if allow_tail and not partial:
            tail = question_tail(raw)
            if tail:
                question = tail[0].upper() + tail[1:]
                return QuestionAnalysis(
                    text=question,
                    normalized=_dedupe_key(question),
                    topic=classify_topic(question),
                    keywords=tuple(sorted(_tokens(question))),
                    confidence=0.72,
                )
        return None

    def analyze_partial(
        self, text: str, *, now: float | None = None
    ) -> QuestionAnalysis | None:
        return self.analyze(text, partial=True, now=now)

    def _detect_follow_up(
        self, sentence: str, ends_with_question: bool, now: float
    ) -> bool:
        previous = self._previous
        if previous is None or now - self._previous_at > self._follow_up_window:
            return False
        normalized = _phrase_text(sentence)
        if not normalized:
            return False
        if any(marker in normalized for marker in _FOLLOW_UP_MARKERS):
            return True
        words = normalized.split()
        if len(words) > 6:
            return False
        if not ends_with_question:
            return False
        first = words[0] if words else ""
        if first in _FOLLOW_UP_STARTS:
            return True
        return any(word in _FOLLOW_UP_PRONOMINAL for word in words)

    def should_answer(
        self, analysis: QuestionAnalysis, *, now: float | None = None
    ) -> bool:
        """Apply cooldown/refinement dedupe and remember the question.

        Only exact repeats are suppressed for the whole cooldown. A question
        that merely extends or shortens a recent one is treated as the same
        question only briefly (streaming partials refined into a final), so a
        new question that happens to share an opener is still answered.
        """
        key = analysis.normalized
        words = key.split()
        if not words:
            return False
        if analysis.is_follow_up:
            if len(words) < 1:
                return False
        elif len(words) < 2 or len(key) < 8:
            # "Présentez-vous." is a complete first question in French.
            return False

        now = time.monotonic() if now is None else now
        cutoff = now - self._cooldown
        self._recent = [(item, stamp) for item, stamp in self._recent if stamp >= cutoff]
        refine_cutoff = now - self._refine_window
        for recent, stamp in self._recent:
            if key == recent:
                return False
            if (
                stamp >= refine_cutoff
                and len(recent) >= 3
                and (key.startswith(recent) or recent.startswith(key))
            ):
                return False
        self._recent.append((key, now))
        if len(self._recent) > 64:
            self._recent = self._recent[-64:]
        self._previous = analysis
        self._previous_at = now
        return True

    @property
    def cooldown(self) -> float:
        return self._cooldown

    def reset_session(self) -> None:
        """Forget follow-up context and dedupe history (keeps the answer cache)."""
        self._recent.clear()
        self._previous = None
        self._previous_at = 0.0

    # -- answering ---------------------------------------------------------
    async def answer(
        self,
        question: str,
        language: str,
        *,
        analysis: QuestionAnalysis | None = None,
        history: list[Message] | None = None,
        transcript_tail: str = "",
        on_delta: Callable[[str], None] | None = None,
    ) -> EngineAnswer:
        query = analysis.retrieval_text if analysis else clean_text(question)
        if not query:
            raise ValueError("The question is empty.")
        if analysis is None:
            analysis = self.analyze(query)

        candidate = await asyncio.to_thread(self._memory.probe, query)
        saved = candidate if self._memory.is_confident(candidate) else None
        topic = analysis.topic if analysis else classify_topic(query)
        follow_up = bool(analysis and analysis.is_follow_up)

        if saved is not None:
            payload = self._saved_payload(saved, topic, follow_up)
            if on_delta is not None:
                on_delta(payload.content)
            return payload

        cache_key = (normalize(query), language or "")
        cached = self._cache_get(cache_key)
        if cached is not None:
            if on_delta is not None:
                on_delta(cached.content)
            meta = dict(cached.meta)
            meta["cached"] = True
            return EngineAnswer(cached.content, meta, cached=True)

        context = await self._retrieve(query, preferred=candidate, topic=topic)
        profile_block = (
            self._profile.verified_block() if self._profile is not None else ""
        )
        content = await self._ai.answer_question(
            question=query,
            language=language,
            context=context,
            transcript_tail=transcript_tail,
            history=history,
            question_kind=topic_kind(topic),
            profile_block=profile_block,
            on_delta=on_delta,
        )
        payload = EngineAnswer(
            content=content,
            meta=self._generated_meta(
                context, candidate, topic, follow_up, cached=False
            ),
        )
        self._cache_put(cache_key, payload)
        logger.info(
            "Question engine answered topic=%s source=%s (%.0f%%)",
            topic,
            payload.meta.get("answer_source"),
            float(payload.meta.get("confidence") or 0.0) * 100,
        )
        return payload

    async def _retrieve(
        self, query: str, preferred: QAMatch | None, *, topic: str = "general"
    ) -> list[RetrievedChunk]:
        exact = await self._exact_saved_answer(query)
        try:
            search_verified = getattr(self._knowledge, "search_verified", None)
            if callable(search_verified):
                hits = await asyncio.to_thread(search_verified, query)
            else:
                hits = await asyncio.to_thread(self._knowledge.search, query)
        except Exception as exc:  # noqa: BLE001 - retrieval is best-effort
            logger.warning("Knowledge retrieval failed: %s", exc)
            hits = []
        targeted = await self._targeted_chunks(query, topic)
        if targeted:
            seen = {chunk.text for chunk in hits}
            hits = [chunk for chunk in targeted if chunk.text not in seen] + hits
        if exact is not None:
            hits = [chunk for chunk in hits if chunk.entry_id != exact.entry_id]
            hits.insert(0, exact)
        if preferred is not None and preferred.entry.id not in {
            chunk.entry_id for chunk in hits
        }:
            hits.insert(0, self._match_chunk(preferred))
        saved_qa = [chunk for chunk in hits if chunk.kind == "qa"]
        other_sources = [chunk for chunk in hits if chunk.kind != "qa"]
        return saved_qa + other_sources

    async def _targeted_chunks(
        self, query: str, topic: str
    ) -> list[RetrievedChunk]:
        categories = _TOPIC_CATEGORIES.get(topic)
        search = getattr(self._knowledge, "search_in_categories", None)
        if not categories or not callable(search):
            return []
        try:
            hits = await asyncio.to_thread(
                search, query, categories, _TARGETED_LIMIT * 4
            )
        except Exception as exc:  # noqa: BLE001 - targeted retrieval is best-effort
            logger.warning("Targeted retrieval failed: %s", exc)
            return []
        # One chunk per source document: a single large CV section or README
        # must not crowd out the other projects the candidate wants to mention.
        selected: list[RetrievedChunk] = []
        seen: set[str] = set()
        for chunk in hits:
            key = chunk.document_id or chunk.entry_id
            if key in seen:
                continue
            seen.add(key)
            selected.append(chunk)
            if len(selected) >= _TARGETED_LIMIT:
                break
        return selected

    async def _exact_saved_answer(self, query: str) -> RetrievedChunk | None:
        lookup = getattr(self._knowledge, "find_saved_answer", None)
        if lookup is None:
            return None
        try:
            entry: KnowledgeEntry | None = await asyncio.to_thread(lookup, query)
        except Exception as exc:  # noqa: BLE001 - exact lookup is best-effort
            logger.warning("Exact answer lookup failed: %s", exc)
            return None
        if entry is None:
            return None
        check_verified = getattr(self._knowledge, "is_entry_verified", None)
        if callable(check_verified) and not check_verified(entry):
            return None
        return RetrievedChunk(
            document_id=entry.source_document_id or entry.id,
            filename=entry.source_name or entry.source_type or "Saved answer",
            text=f"Question: {entry.title}\nAnswer: {entry.content}",
            score=1.0,
            entry_id=entry.id,
            title=entry.title,
            category=entry.category,
            kind=entry.kind,
            source_type=entry.source_type,
            source_url=entry.source_url,
        )

    @staticmethod
    def _match_chunk(match: QAMatch) -> RetrievedChunk:
        entry = match.entry
        text = f"Question: {entry.title}\nAnswer: {entry.content}"
        if entry.alternative_questions:
            text += "\nAlternative phrasings: " + " | ".join(
                entry.alternative_questions
            )
        return RetrievedChunk(
            document_id=entry.source_document_id or entry.id,
            filename=entry.source_name or entry.title or "Saved answer",
            text=text,
            score=match.confidence,
            entry_id=entry.id,
            title=entry.title,
            category=entry.category,
            kind="qa",
            source_type=entry.source_type,
            source_url=entry.source_url,
        )

    @staticmethod
    def _saved_payload(match: QAMatch, topic: str, follow_up: bool) -> EngineAnswer:
        entry = match.entry
        meta = {
            "sources": [entry.source_name or entry.title or "Saved answer"],
            "needs_confirmation": False,
            "answer_source": "saved_qa",
            "confidence": round(match.confidence, 4),
            "match_confidence": round(match.confidence, 4),
            "matched_question": match.matched_question,
            "matched_entry_id": entry.id,
            "match_exact": match.exact,
            "topic": topic,
            "follow_up": follow_up,
            "cached": False,
        }
        return EngineAnswer(entry.content, meta)

    @staticmethod
    def _generated_meta(
        context: list[RetrievedChunk],
        match: QAMatch | None,
        topic: str,
        follow_up: bool,
        *,
        cached: bool,
    ) -> dict:
        documents = [chunk for chunk in context if chunk.kind != "qa"]
        if documents:
            source = "portfolio" if any(
                chunk.category in _PORTFOLIO_CATEGORIES
                or chunk.source_type in _PORTFOLIO_SOURCES
                for chunk in documents
            ) else "cv"
            confidence = min(1.0, max(float(chunk.score or 0.0) for chunk in documents))
        else:
            source = "ai"
            confidence = float(match.confidence) if match is not None else 0.0
        meta = {
            "sources": sorted(
                {chunk.filename for chunk in context if chunk.filename}
            ),
            "needs_confirmation": not context,
            "answer_source": source,
            "confidence": round(confidence, 4),
            "topic": topic,
            "follow_up": follow_up,
            "cached": cached,
        }
        if match is not None:
            meta.update(
                {
                    "match_confidence": round(match.confidence, 4),
                    "matched_question": match.matched_question,
                    "matched_entry_id": match.entry.id,
                    "match_exact": match.exact,
                }
            )
        return meta

    # -- cache -------------------------------------------------------------
    def _cache_get(self, key: tuple[str, str]) -> EngineAnswer | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        stored_at, payload = entry
        if self._cache_ttl and time.monotonic() - stored_at > self._cache_ttl:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return payload

    def _cache_put(self, key: tuple[str, str], payload: EngineAnswer) -> None:
        self._cache[key] = (time.monotonic(), payload)
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    def invalidate_cache(self) -> None:
        self._cache.clear()

    @property
    def cache_size(self) -> int:
        return len(self._cache)
