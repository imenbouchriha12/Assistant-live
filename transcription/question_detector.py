"""Detect complete interview questions and suppress repeated ones.

The copilot should answer questions, not every finalized sentence. Final
segments are scanned sentence by sentence. A segment qualifies when it looks
interrogative in English, French or Arabic — either through punctuation or an
interrogative/request opener ("tell me about…", "parlez-moi de…", "حدثني عن…").
"""

from __future__ import annotations

import re
import time
import unicodedata

from transcription.segmenting import clean_text, split_sentences

_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_TASHKEEL = re.compile(r"[\u064B-\u0652\u0670\u0640]")

_LEAD_FILLERS = {
    "so", "and", "ok", "okay", "well", "now", "then", "alright", "right",
    "um", "uh", "hmm",
    "bon", "alors", "donc", "ben", "euh", "voila", "maintenant", "ecoutez",
    "et", "puis", "ensuite", "apres",
    # Greetings and courtesies often precede the actual request
    # ("Bonjour Émile, présentez-vous.").
    "bonjour", "bonsoir", "salut", "merci", "hello", "hi", "hey",
    "طيب", "حسنا", "إذا", "اذاً", "يعني", "الآن", "الان", "ثم",
}

_EN_INTERROGATIVE = {
    "what", "why", "how", "when", "where", "who", "whom", "whose", "which",
    "do", "does", "did", "can", "could", "would", "should", "shall", "will",
    "is", "are", "was", "were", "am", "have", "has", "had", "may", "might",
    "must",
}
_EN_PROMPT_OPENERS = {
    "tell", "walk", "describe", "explain", "give", "talk", "share", "discuss",
    "define", "compare", "imagine", "suppose", "outline", "summarise",
    "summarize", "consider", "example",
}
_FR_INTERROGATIVE = {
    "comment", "pourquoi", "quand", "qui", "quel", "quelle", "quels",
    "quelles", "combien", "que", "quoi",
    "est", "es", "etes", "suis", "sommes", "sont", "serais", "seriez",
    "serait", "seraient", "as", "ai", "avons", "avez", "ont", "aurais",
    "auriez", "aurait", "peux", "peut", "pouvons", "pouvez", "pourrais",
    "pourriez", "dois", "doit", "devons", "devez", "devrais", "devriez",
    "veux", "veut", "voulez", "voudrais", "voudriez", "allez", "va",
}
_FR_PROMPT_OPENERS = {
    "racontez", "raconte", "parlez", "parle", "presentez", "presente",
    "presenter", "decrivez", "decris", "decrire", "expliquez", "explique",
    "donnez", "donne", "citez", "cite", "resumez", "resume", "comparez",
    "imaginez", "expliquer", "developpez", "developper", "parler",
    "raconter", "donner", "detaille", "detailler", "dire", "decrire",
    "resumer", "comparer", "citer",
}
_AR_INTERROGATIVE = {
    "هل", "ما", "ماذا", "لماذا", "كيف", "متى", "أين", "اين", "من", "كم",
    "أي", "اي", "أنى", "انى",
}
_AR_PROMPT_OPENERS = {
    "حدثني", "حدثنى", "أخبرني", "اخبرني", "صف", "اشرح", "وضح", "بين",
    "تكلم", "تحدث", "ممكن", "أعطني", "اعطني", "اذكر", "عرف", "قارن",
}

# Openers that need the following tokens to build a request.
_EN_PROMPT_PHRASES = (
    ("tell", "me", "about"),
    ("walk", "me", "through"),
    ("talk", "me", "through"),
    ("give", "me", "an", "example"),
    ("share", "an", "example"),
    ("let", "s", "talk"),
    ("let", "s", "discuss"),
    ("let", "s", "start"),
    ("what", "is"),
    ("what", "are"),
    ("how", "would"),
    ("how", "do"),
    ("why", "do"),
    ("can", "you"),
    ("could", "you"),
    ("would", "you"),
    # Statement-order questions lose their "?" in live transcripts.
    ("you", "have", "ever"),
    ("you", "have", "already"),
    ("you", "ever"),
    ("you", "know"),
    ("you", "ve", "ever"),
)
_FR_PROMPT_PHRASES = (
    ("est", "ce", "que"),
    ("qu", "est", "ce", "que"),
    ("racontez", "moi"),
    ("parlez", "moi"),
    ("presentez", "vous"),
    ("donnez", "moi"),
    ("pouvez", "vous"),
    ("pourriez", "vous"),
    ("comment", "est"),
    ("pourquoi", "est"),
    # Spoken French often leads with the subject ("Vous pouvez me parler…")
    # without any question mark after a quiet, partially transcribed sentence.
    ("vous", "pouvez"),
    ("vous", "pourriez"),
    ("vous", "voulez"),
    ("vous", "voudriez"),
    ("tu", "peux"),
    ("tu", "pourrais"),
    ("tu", "veux"),
    ("tu", "voudrais"),
    # Statement-order questions lose their "?" in live transcripts
    # ("Vous avez déjà travaillé sur des projets d'IA").
    ("vous", "avez", "deja"),
    ("vous", "avez", "jamais"),
    ("vous", "etes", "deja"),
    ("tu", "as", "deja"),
    ("tu", "as", "jamais"),
    ("tu", "es", "deja"),
    ("vous", "connaissez"),
    ("tu", "connais"),
    ("vous", "maitrisez"),
    ("tu", "maitrises"),
)
_AR_PROMPT_PHRASES = (
    ("ما", "هو"),
    ("ما", "هي"),
    ("حدثني", "عن"),
    ("أخبرني", "عن"),
    ("اخبرني", "عن"),
    ("صف", "لي"),
    ("اشرح", "لي"),
)

# Batch STT chunks are joined without punctuation, so a question can sit in
# the middle of one long "sentence". These strong openers mark where the
# interviewer's question actually starts.
_RUNON_TRIGGERS = frozenset(
    {
        "comment", "pourquoi", "combien", "quand", "quel", "quelle", "quels",
        "quelles", "qui", "quoi",
        "what", "why", "how", "when", "where", "who", "whom", "which",
        "لماذا", "كيف", "متى", "أين", "اين", "كم", "ماذا", "هل", "أي", "اي",
    }
)
# "je sais comment faire" is a statement, not a question for the copilot.
_RUNON_BLOCKERS = frozenset(
    {"sais", "sait", "savez", "savons", "savoir", "know", "knows", "knew"}
)
# Number of leading words tolerated before a French prompt phrase
# (greetings, interviewer name, "écoutez Emile, ...").
_LEADING_TOKENS = 2


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _fold_arabic(text: str) -> str:
    text = _TASHKEEL.sub("", text)
    return (
        text.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
    )


def normalize(text: str) -> str:
    """Case-folded, accent-free form used for matching and dedupe."""
    text = _strip_accents(clean_text(text).replace("’", "'"))
    return _fold_arabic(text).casefold()


def _tokens(normalized: str) -> list[str]:
    tokens = _WORD.findall(normalized)
    while tokens and tokens[0] in _LEAD_FILLERS:
        tokens.pop(0)
    return tokens


def _starts_with(tokens: list[str], phrase: tuple[str, ...]) -> bool:
    return tuple(tokens[: len(phrase)]) == phrase


def _starts_with_leading(tokens: list[str], phrase: tuple[str, ...]) -> bool:
    """Allow a short lead-in before the phrase ("Bonjour Émile, présentez-vous")."""
    limit = min(len(tokens), _LEADING_TOKENS + 1)
    return any(tuple(tokens[start : start + len(phrase)]) == phrase for start in range(limit))


def _is_interrogative(tokens: list[str], has_qmark: bool) -> bool:
    if not tokens:
        return False
    first = tokens[0]
    if first in _EN_INTERROGATIVE or first in _FR_INTERROGATIVE or first in _AR_INTERROGATIVE:
        return True
    if any(_starts_with(tokens, phrase) for phrase in _EN_PROMPT_PHRASES):
        return True
    if any(_starts_with_leading(tokens, phrase) for phrase in _FR_PROMPT_PHRASES):
        return True
    if any(_starts_with(tokens, phrase) for phrase in _AR_PROMPT_PHRASES):
        return True
    if first in _EN_PROMPT_OPENERS or first in _FR_PROMPT_OPENERS or first in _AR_PROMPT_OPENERS:
        return len(tokens) >= 3
    if first in {"ou", "où"} and has_qmark:
        return True
    return False


def is_complete_question(text: str) -> bool:
    cleaned = clean_text(text)
    if not cleaned:
        return False
    tokens = _tokens(normalize(cleaned))
    # Short French prompts such as « Présentez-vous » are valid questions.
    if len(tokens) < 2:
        return False
    has_qmark = "?" in cleaned or "؟" in cleaned
    if _is_interrogative(tokens, has_qmark):
        return True
    # Declarative-looking sentence explicitly punctuated as a question
    # ("You led the migration yourself?").
    return has_qmark


def question_tail(text: str) -> str | None:
    """Recover a question buried in a punctuation-free run-on transcript.

    Live batch chunks are concatenated without sentence breaks, so the last
    sentence can start with earlier chatter ("merci. merci. comment tu
    réalises le projet"). Walk back from the last interrogative opener and
    return the tail that reads as a complete question.
    """
    tokens = _tokens(normalize(text))
    if len(tokens) < 3:
        return None
    for index in range(len(tokens) - 3, -1, -1):
        if tokens[index] not in _RUNON_TRIGGERS:
            continue
        if index and tokens[index - 1] in _RUNON_BLOCKERS:
            continue
        tail = " ".join(tokens[index:])
        if is_complete_question(tail):
            return tail
    return None


def detect_question(text: str) -> str | None:
    """Return the last complete question inside ``text``, if any."""
    cleaned = clean_text(text)
    if not cleaned:
        return None
    sentences = split_sentences(cleaned) or [cleaned]
    for sentence in reversed(sentences):
        if is_complete_question(sentence):
            return sentence
    return question_tail(cleaned)


class QuestionGate:
    """Cooldown + normalized-prefix dedupe for auto-answer triggers."""

    def __init__(self, cooldown: float = 15.0, history: int = 32) -> None:
        self.cooldown = cooldown
        self._history_size = history
        self._recent: list[tuple[str, float]] = []

    def reset(self) -> None:
        self._recent.clear()

    def accept(self, text: str, now: float | None = None) -> bool:
        key = normalize(text).strip(" ?!.,;:؟؟")
        if len(key) < 12 or len(key.split()) < 3:
            return False
        now = time.monotonic() if now is None else now
        cutoff = now - self.cooldown
        self._recent = [(item, stamp) for item, stamp in self._recent if stamp >= cutoff]
        for recent, _ in self._recent:
            if key == recent:
                return False
            # A streaming final can repeat the tail of an earlier accepted
            # question ("How do you…" then "How do you handle conflict?").
            if key.startswith(recent) or recent.startswith(key):
                return False
        self._recent.append((key, now))
        if len(self._recent) > self._history_size:
            self._recent = self._recent[-self._history_size :]
        return True
