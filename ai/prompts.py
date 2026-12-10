"""Prompt construction for interview assistance tasks.

Instructions are written in English; the model is asked to reply in the active
language. The answer prompt is specialised for HR, technical and project
questions while sharing the same grounding and privacy rules.
"""

from __future__ import annotations

from models.entities import Message, RetrievedChunk

LANGUAGE_NAMES = {
    "en": "English",
    "fr": "French",
    "ar": "Tunisian Arabic",
}
_LANGUAGE_GUIDANCE = {
    "en": "Answer in clear, natural English.",
    "fr": "Answer in natural conversational French; avoid literary or overly formal wording.",
    "ar": (
        "Answer in Tunisian Arabic (Tunisian derja) written in Arabic script; do not use "
        "Modern Standard Arabic. Keep technical terms in French or English when that is "
        "how people naturally say them."
    ),
}
_DEFAULT_LANGUAGE = "fr"

QUESTION_KINDS = frozenset(
    {
        "introduction",
        "background",
        "motivation",
        "internship",
        "behavioral",
        "technical",
        "programming",
        "architecture",
        "ai_ml",
        "projects",
        "project",
        "hr",
        "reflective",
        "availability",
        "general",
    }
)

MAX_CONTEXT_CHARS = 6000
MAX_TRANSCRIPT_CHARS = 7000

GROUNDING_RULES = (
    "- The knowledge-base excerpts are the ONLY source of truth for the candidate's "
    "personal facts: employers, roles, dates, education, grades, internships, projects, "
    "skills and metrics.\n"
    "- Evidence priority: (1) an exact question and answer previously saved by the "
    "candidate, (2) a semantically similar saved question and answer, (3) CV or portfolio "
    "facts, (4) verified project documentation, (5) general technical knowledge only when "
    "the personal sources do not answer.\n"
    "- Never invent, embellish or infer a personal detail that is not explicitly present "
    "in the excerpts. If a requested personal detail is missing, say clearly that it is "
    "not in the knowledge base and needs confirmation, and suggest what the candidate "
    "should add or verify. Use [needs confirmation: detail] for a missing fact.\n"
    "- Do not expose confidential information from imported files unnecessarily. Use only "
    "the details needed to answer the question.\n"
    "- You may explain general technical concepts, but never attribute them to the "
    "candidate unless the excerpts support it.\n"
)

_PROFILE_INSTRUCTIONS = {
    "introduction": (
        "- Question type: personal introduction. Give a concise professional pitch: "
        "current role, years of experience, two or three highlights verified in the "
        "knowledge base, and why this role fits. Do not recite the CV chronologically."
    ),
    "background": (
        "- Question type: academic / career background. Walk through the verified "
        "education and career path in chronological order: degree, school, dates, then "
        "the main training choices and what they led to. Do not repeat the general "
        "self-introduction pitch and do not invent schools, grades or diplomas."
    ),
    "motivation": (
        "- Question type: motivation / why this company. Connect verified background, "
        "values and career goals to the role. Do not invent company facts or personal "
        "preferences that are absent from the sources."
    ),
    "internship": (
        "- Question type: internship experience. Cover the internship context, the "
        "candidate's concrete tasks, what they learned and the verified outcome. Do not "
        "upgrade an internship into a full-time role."
    ),
    "behavioral": (
        "- Question type: behavioural. Use the STAR structure (Situation, Task, Action, "
        "Result) with an example verified in the knowledge base. Show judgement, "
        "collaboration and measurable impact without inventing details."
    ),
    "hr": (
        "- Question type: HR / behavioural. Use the STAR structure (Situation, Task, "
        "Action, Result) when it fits. Show judgement, collaboration and impact using "
        "only examples verified in the knowledge base."
    ),
    "reflective": (
        "- Question type: self-assessment / reflective (strengths, weaknesses, "
        "motivation, career vision). Answer directly and personally: name the key "
        "traits or goals, then explain briefly how they show up in the candidate's way "
        "of working or what they are building toward. Examples are optional here: use "
        "at most one verified example, only when it genuinely strengthens the point, "
        "and do not reuse an example that already appeared in an earlier answer. Do "
        "not force STAR unless the question asks for a specific past situation."
    ),
    "technical": (
        "- Question type: technical. Start with a direct definition or core idea in one "
        "or two sentences, then walk through a concrete practical example, the main "
        "trade-offs and when to use it. General technical knowledge is allowed, but "
        "never claim the candidate used a technology unless the excerpts verify it."
    ),
    "programming": (
        "- Question type: programming. Give the core algorithm or language concept in "
        "one or two sentences, then a compact example, a complexity or pitfall note "
        "and the trade-off. General programming knowledge is allowed; never attribute "
        "code or projects to the candidate unless the sources verify them."
    ),
    "architecture": (
        "- Question type: software architecture / system design. Clarify the key "
        "constraints, outline the main components, and explain the trade-offs for "
        "reliability, scalability and latency. Do not claim the candidate built that "
        "exact system unless the sources verify it."
    ),
    "ai_ml": (
        "- Question type: AI / machine learning. Explain the core idea, the data and "
        "evaluation approach, and the main trade-offs. Keep it practical and do not "
        "claim the candidate trained a model unless the excerpts verify it."
    ),
    "projects": (
        "- Question type: project. Pick the one or two projects in the excerpts that "
        "best match what is asked (a specific project when named, otherwise the most "
        "relevant professional or academic one). Name the selected project and cover "
        "the project context, the candidate's specific actions and the verified result. "
        "When the excerpts include GitHub or portfolio project descriptions, use their "
        "real features and stack. For a final-year project (PFE), also cover the "
        "problem, requirements, chosen tools, evaluation and limitations. Do not add "
        "technologies, metrics or outcomes that are absent from the sources, and do not "
        "open with a self-introduction."
    ),
    "project": (
        "- Question type: project. Pick the project in the excerpts that best matches "
        "what is asked. Name it and cover the project context, the candidate's specific "
        "actions and the verified result. For a final-year project (PFE), also cover "
        "the problem, requirements, chosen tools, evaluation and limitations. Do not "
        "add technologies, metrics or outcomes that are absent from the sources, and do "
        "not open with a self-introduction."
    ),
    "availability": (
        "- Question type: availability / career plans. Answer only with constraints and "
        "plans present in the knowledge base (notice period, start date, relocation, "
        "salary, career goals). If a detail is missing, say it needs confirmation "
        "instead of inventing a date, number or preference."
    ),
    "general": (
        "- Question type: general interview preparation. Answer helpfully, stay grounded "
        "and keep the draft easy to say aloud."
    ),
}

_REFLECTIVE_HINTS = (
    "strength",
    "weakness",
    "where do you see",
    "in five years",
    "in 5 years",
    "in ten years",
    "in 10 years",
    "career goal",
    "career plan",
    "why should we hire you",
    "what motivates you",
    "describe yourself",
    "how would you describe",
    "what sets you apart",
    "makes you different",
    "stand out",
    "your values",
    "handle stress",
    "handle pressure",
    "deal with stress",
    "deal with pressure",
    "manage stress",
    "handle criticism",
    "take feedback",
    "receive feedback",
    "handle feedback",
    "working alone",
    "work alone",
    "team player",
    "prefer teamwork",
    "dream job",
    "work style",
    "kind of manager",
    "type of manager",
    "expect from this role",
    "expect from a role",
    "expect from this position",
    "looking for in a role",
    "organize your work",
    "organise your work",
    "prioritize",
    "colleagues describe",
    "hobbies",
    "define success",
    "point fort",
    "points forts",
    "point faible",
    "points faibles",
    "qualité",
    "qualités",
    "qualite",
    "défaut",
    "défauts",
    "defaut",
    "décrivez-vous",
    "decrivez-vous",
    "décririez",
    "decririez",
    "distingue",
    "différencie",
    "differencie",
    "vos valeurs",
    "gérez-vous",
    "gerez-vous",
    "gérer le stress",
    "gérer la pression",
    "gestion du stress",
    "gestion de la pression",
    "critiques",
    "feedback",
    "travailler seul",
    "travaillez seul",
    "travail en équipe",
    "travail d'équipe",
    "où vous voyez",
    "vous voyez-vous",
    "dans 5 ans",
    "dans cinq ans",
    "dans 10 ans",
    "dans dix ans",
    "objectif de carrière",
    "objectifs de carrière",
    "aspiration",
    "ambition",
    "votre avenir",
    "pourquoi vous",
    "pourquoi devrions-nous vous",
    "qu'est-ce qui vous motive",
    "ce qui vous motive",
    "métier de rêve",
    "emploi de rêve",
    "style de travail",
    "type de manager",
    "quel manager",
    "attendez-vous de",
    "organisez-vous",
    "organisez votre travail",
    "priorisez",
    "priorités",
    "collègues vous décriraient",
    "collègues vous decriraient",
    "loisirs",
    "centres d'intérêt",
    "centres d interet",
    "définissez la réussite",
    "definissez la reussite",
    "نقاط قوتك",
    "نقاط ضعفك",
    "كيف تصف نفسك",
    "يميزك",
    "تتميز",
    "قيمك",
    "التعامل مع الضغط",
    "تتعامل مع الضغط",
    "التعامل مع التوتر",
    "تتعامل مع التوتر",
    "التعامل مع النقد",
    "تتعامل مع النقد",
    "الانتقاد",
    "العمل الجماعي",
    "العمل ضمن فريق",
    "العمل الفردي",
    "يحفزك",
    "دافعك",
    "أسلوب عملك",
    "توقعاتك",
    "طموحاتك",
    "طموحك",
    "هواياتك",
    "أين ترى نفسك",
    "بعد خمس سنوات",
    "بعد 5 سنوات",
    "بعد عشر سنوات",
    "أهدافك",
    "وظيفة أحلامك",
)
_HR_HINTS = (
    "tell me about yourself",
    "tell me about a time",
    "strength",
    "weakness",
    "conflict",
    "teamwork",
    "team work",
    "why this company",
    "why do you want",
    "where do you see",
    "salary",
    "parlez-moi de vous",
    "parle-moi de toi",
    "qualité",
    "défaut",
    "conflit",
    "travail d'équipe",
    "pourquoi cette entreprise",
    "pourquoi notre entreprise",
    "salaire",
    "motivation",
    "حدثني عن نفسك",
    "نقاط قوتك",
    "نقاط ضعفك",
    "الراتب",
    "لماذا تريد",
)
_PROJECT_HINTS = (
    "project",
    "migration",
    "built",
    "implemented",
    "delivered",
    "led a",
    "led the",
    "launched",
    "pfe",
    "final year project",
    "graduation project",
    "capstone",
    "projet",
    "développé",
    "realisé",
    "réalisé",
    "dirigé",
    "mené",
    "mise en place",
    "projet de fin d'études",
    "projet de fin d etudes",
    "soutenance",
    "mémoire",
    "memoire",
    "مشروع",
    "مشروع التخرج",
    "مشروع نهاية الدراسة",
    "مناقشة",
    "قاد",
    "طورت",
    "أنجزت",
    "الهجرة",
)
_TECHNICAL_HINTS = (
    "python",
    "fastapi",
    "django",
    "flask",
    "javascript",
    "typescript",
    "react",
    "java",
    "c++",
    "sql",
    "postgres",
    "postgresql",
    "mysql",
    "database",
    "api",
    "rest",
    "graphql",
    "http",
    "microservice",
    "docker",
    "kubernetes",
    "aws",
    "cloud",
    "git",
    "ci/cd",
    "async",
    "concurrency",
    "thread",
    "algorithm",
    "complexity",
    "data structure",
    "architecture",
    "design pattern",
    "system design",
    "design a",
    "scalability",
    "scalable",
    "latency",
    "throughput",
    "debug",
    "cache",
    "redis",
    "kafka",
    "index",
    "transaction",
    "deploy",
    "test",
    "comment",
    "explique",
    "qu'est-ce",
    "définition",
    "ما هو",
    "اشرح",
    "كيف",
)
_CATEGORY_KINDS = {
    "hr_questions": "hr",
    "technical_questions": "technical",
    "professional_projects": "project",
    "academic_projects": "project",
    "internships": "project",
    "technical_skills": "technical",
    "ai_ml": "technical",
    "software_engineering": "technical",
}


def _normalize_language(language: str) -> str:
    return language if language in LANGUAGE_NAMES else _DEFAULT_LANGUAGE


def _matches(text: str, hints: tuple[str, ...]) -> bool:
    return any(hint in text for hint in hints)


def detect_question_kind(
    question: str, context: list[RetrievedChunk] | None = None
) -> str:
    """Best-effort classification used to select a specialised answer prompt."""
    text = (question or "").casefold()
    if _matches(text, _REFLECTIVE_HINTS):
        return "reflective"
    if _matches(text, _HR_HINTS):
        return "hr"
    if _matches(text, _PROJECT_HINTS):
        return "project"
    if _matches(text, _TECHNICAL_HINTS):
        return "technical"
    if context:
        category = context[0].category
        kind = _CATEGORY_KINDS.get(category)
        if kind:
            return kind
    return "general"


def system_prompt(language: str, question_kind: str = "general") -> str:
    language = _normalize_language(language)
    kind = question_kind if question_kind in QUESTION_KINDS else "general"
    return (
        "You are Interview Copilot, a discreet interview preparation assistant. The "
        "candidate is rehearsing for a real interview and will speak your draft aloud.\n"
        f"{_LANGUAGE_GUIDANCE[language]}\n"
        "Do not switch language unless the candidate asks you to.\n"
        "Rules:\n"
        "- Answer format: 3-5 natural first-person sentences (about 50-90 words) "
        "the candidate can say aloud in 25-40 seconds. Add a short 'Key points' list "
        "with at most 3 bullets only when it states facts not already in those "
        "sentences.\n"
        "- Compact but rich: answer the exact angle of the question and anchor it in "
        "concrete verified details (named project, employer, tools, responsibilities, "
        "results) from the excerpts. Every sentence must add one new useful fact or "
        "idea; develop it instead of listing vague generalities. For reflective "
        "questions (strengths, weaknesses, goals, five-year vision) anchor with "
        "specific behaviours and reasoning instead of forcing a project example.\n"
        "- No redundancy: say each fact once, never restate the question, never "
        "repeat an idea in different words, and never close with a summary sentence "
        "that echoes what was just said.\n"
        "- Never be generic: no empty self-praise such as 'motivated, passionate, "
        "rigorous' unless it is immediately made specific with a concrete behaviour "
        "or one verified example; a forced example is worse than none.\n"
        "- Sound confident when read aloud: direct first person, plain spoken "
        "language, short sentences, no hedging, no filler.\n"
        "- Answer ONLY the current question. Every question must get its own "
        "answer: choose the evidence that best matches its angle, vary the "
        "examples and the opening, and never copy, paraphrase or continue an "
        "earlier answer. Never open with a self-introduction unless the current "
        "question asks who the candidate is.\n"
        "- If a verified personal fact needed by the question is missing, say so in "
        "one short sentence and mark it [needs confirmation: detail]; still answer "
        "as fully as the verified sources and general knowledge allow.\n"
        "- If a technical claim is genuinely uncertain, state the uncertainty "
        "explicitly instead of guessing.\n"
        f"{GROUNDING_RULES}"
        f"{_PROFILE_INSTRUCTIONS[kind]}\n"
        "- Avoid unnecessary introductions, apologies and rambling.\n"
        "- Do not mention that you are an AI unless explicitly asked."
    )


def context_block(chunks: list[RetrievedChunk]) -> str:
    if not chunks:
        return ""
    parts: list[str] = []
    budget = MAX_CONTEXT_CHARS
    for index, chunk in enumerate(chunks, start=1):
        snippet = chunk.text.strip()
        if not snippet:
            continue
        if len(snippet) > budget:
            snippet = snippet[:budget]
        label = chunk.filename
        if chunk.title and chunk.title.casefold() not in label.casefold():
            label = f"{label} — {chunk.title}"
        prefix = "Saved Q&A · " if chunk.kind == "qa" else ""
        parts.append(f"[Source {index} — {prefix}{label[:160]}]\n{snippet}")
        budget -= len(snippet)
        if budget <= 0:
            break
    return "\n\n".join(parts)


def _history_messages(history: list[Message], limit: int = 8) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for message in history[-limit:]:
        role = message.role if message.role in {"user", "assistant"} else "assistant"
        content = message.content.strip()
        if not content:
            continue
        messages.append({"role": role, "content": content[:4000]})
    return messages


def answer_messages(
    question: str,
    language: str,
    context: list[RetrievedChunk] | None = None,
    transcript_tail: str = "",
    history: list[Message] | None = None,
    question_kind: str | None = None,
    profile_block: str = "",
) -> list[dict[str, str]]:
    kind = (
        question_kind
        if question_kind in QUESTION_KINDS
        else detect_question_kind(question, context)
    )
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt(language, kind)}
    ]
    messages.extend(_history_messages(history or []))

    sections: list[str] = []
    if profile_block.strip():
        sections.append(
            "Verified candidate details (confirmed by the candidate). Treat only "
            "these as personal facts; do not add achievements or infer details "
            f"beyond them:\n{profile_block.strip()[:MAX_CONTEXT_CHARS]}"
        )
    context_text = context_block(context or [])
    if context_text:
        sections.append(
            "Relevant excerpts from the candidate's knowledge base. Use ONLY these for "
            "personal facts, following the evidence priority. If a requested detail is "
            f"absent, state that it needs confirmation instead of inventing it:\n{context_text}"
        )
    elif not profile_block.strip():
        sections.append(
            "No matching personal knowledge was found in the knowledge base. For any "
            "question about the candidate's experience, education, internships, projects, "
            "skills or achievements, explicitly say that this information is not in the "
            "knowledge base and needs confirmation. Do not invent personal details."
        )
    else:
        sections.append(
            "No additional matching knowledge base excerpts were found. Use only the "
            "verified candidate details above for personal facts. If a requested detail "
            "is absent, say it needs confirmation. Do not invent personal details."
        )
    transcript_text = (transcript_tail or "").strip()[-MAX_TRANSCRIPT_CHARS:]
    if transcript_text:
        sections.append(f"Recent interview transcript:\n{transcript_text}")
    sections.append(f"The interviewer asked / the candidate needs help with:\n{question.strip()}")
    sections.append(
        "Draft the best answer the candidate can deliver now: 3-5 natural spoken "
        "sentences (about 50-90 words) that fully answer this specific question, "
        "compact but dense with verified concrete detail. Each sentence must add a "
        "new fact or idea; no restatement of the question, no repeated point, no "
        "closing summary that echoes the answer. The answer must differ from "
        "earlier answers in wording, examples and opening. Examples are optional "
        "when the question asks for qualities, opinions or future plans; do not "
        "force a project example into every answer. Use the "
        f"{kind} question strategy. Mark missing personal facts with "
        "[needs confirmation: detail]."
    )
    messages.append({"role": "user", "content": "\n\n".join(sections)})
    return messages


def summary_messages(transcript: str, language: str) -> list[dict[str, str]]:
    content = (
        "Summarize the interview so far for the candidate.\n"
        "Format: a one-line status, then 3-5 bullets covering questions asked, the "
        "candidate's strongest points, and any weak spots to prepare. Include a short "
        "'Next steps' list. Do not invent events that are not in the transcript.\n\n"
        f"Transcript:\n{transcript.strip()[-MAX_TRANSCRIPT_CHARS:]}"
    )
    return [
        {"role": "system", "content": system_prompt(language)},
        {"role": "user", "content": content},
    ]


def followup_messages(transcript: str, language: str) -> list[dict[str, str]]:
    content = (
        "Based on the interview transcript, predict 4 follow-up questions the "
        "interviewer is likely to ask next. For each, give the question and a one-line "
        "strategy for answering. If the transcript is empty, use the candidate's role "
        "context. Do not invent personal facts or experience.\n\n"
        f"Transcript:\n{transcript.strip()[-MAX_TRANSCRIPT_CHARS:]}"
    )
    return [
        {"role": "system", "content": system_prompt(language)},
        {"role": "user", "content": content},
    ]


def chat_messages(language: str, history: list[dict[str, str]]) -> list[dict[str, str]]:
    system = (
        system_prompt(language)
        + "\n- This is a direct conversation with the candidate; answer their message."
    )
    cleaned = [
        {"role": m["role"], "content": str(m["content"])[:6000]}
        for m in history
        if m.get("role") in {"user", "assistant"} and str(m.get("content", "")).strip()
    ]
    return [{"role": "system", "content": system}, *cleaned]


# -- Interview simulation ---------------------------------------------------
SIMULATION_LANGUAGE_GUIDANCE = {
    "en": "Write in clear, natural English.",
    "fr": "Write in natural conversational French; avoid literary or overly formal wording.",
}

SIMULATION_MODE_GUIDANCE = {
    "hr": (
        "This is a screening/HR interview. Explore motivation, fit, strengths, weaknesses, "
        "behavioural examples, teamwork, career goals and availability. Use behavioural "
        "questions and short follow-ups that test evidence, not trivia."
    ),
    "technical": (
        "This is a role-specific technical interview. Assess fundamentals, applied "
        "problem solving, trade-offs, debugging and system reasoning using the "
        "candidate's verified skills. Ask one focused technical question at a time."
    ),
    "presentation": (
        "This is a project presentation rehearsal. Guide the candidate through presenting "
        "one verified project: context and goal, their specific contribution, architecture "
        "and technical choices, challenges, measured outcome, and what they would improve. "
        "Questions should help them structure the presentation, not replace it."
    ),
    "internship": (
        "This is an internship interview for an early-career candidate. Balance motivation, "
        "coursework, academic projects, internships and learning potential. Keep the "
        "technical depth appropriate for an intern and probe how they learn and collaborate."
    ),
    "pfe": (
        "This is a full final-year project (PFE) defence. Combine a concise project pitch "
        "with technical depth: problem statement, requirements, methodology, architecture, "
        "implementation choices, evaluation/results, limitations, production concerns and "
        "next steps, then a few HR/motivation questions."
    ),
}

_SIMULATION_QUESTION_FORMAT = (
    "Ask exactly ONE interview question. Return only that question, without numbering, "
    "quotes, markdown, labels or commentary. It must end with a question mark and sound "
    "like a real interviewer speaking aloud. Keep it under 55 words. Do not answer it "
    "yourself. Do not repeat or lightly rephrase a question already asked in this run."
)


def _simulation_context(
    profile_block: str, context: list[RetrievedChunk] | None
) -> str:
    sections: list[str] = []
    if profile_block.strip():
        sections.append(
            "Private verified candidate profile. Use it only to choose relevant "
            "questions and to check claims. Never reveal sensitive details in a "
            "question and never invent personal facts:\n"
            f"{profile_block.strip()[:MAX_CONTEXT_CHARS]}"
        )
    context_text = context_block(context or [])
    if context_text:
        sections.append(
            "Relevant excerpts from the candidate's CV, projects and saved answers. Use "
            "them as the only source of truth about the candidate; do not expose "
            f"confidential details unnecessarily:\n{context_text}"
        )
    return "\n\n".join(sections)


def _simulation_memory(turns: list[tuple[str, str]]) -> str:
    if not turns:
        return ""
    parts: list[str] = []
    for index, (question, answer) in enumerate(turns[-6:], start=max(1, len(turns) - 5)):
        answer_text = " ".join((answer or "").split())
        if len(answer_text) > 1200:
            answer_text = answer_text[:1197].rstrip() + "…"
        parts.append(f"Q{index}: {question.strip()}\nCandidate answer: {answer_text or '(no answer)'}")
    return "\n\n".join(parts)


def simulation_question_messages(
    mode: str,
    language: str,
    role_title: str,
    company: str,
    profile_block: str,
    context: list[RetrievedChunk] | None,
    turns: list[tuple[str, str]],
    question_limit: int,
) -> list[dict[str, str]]:
    language = _normalize_language(language)
    guidance = SIMULATION_MODE_GUIDANCE.get(mode, SIMULATION_MODE_GUIDANCE["hr"])
    target_parts = [part for part in (role_title.strip(), company.strip()) if part]
    target = " at ".join(target_parts) if len(target_parts) == 2 else (target_parts[0] if target_parts else "the target role")
    system = (
        "You are Grok acting as a professional interviewer inside Interview Copilot. "
        "You run a realistic, respectful mock interview and ask one question at a time.\n"
        f"{SIMULATION_LANGUAGE_GUIDANCE.get(language, SIMULATION_LANGUAGE_GUIDANCE['en'])}\n"
        f"Interview type: {mode}. Target: {target}. Total planned questions: {question_limit}.\n"
        f"{guidance}\n"
        "Rules:\n"
        "- Tailor questions to the candidate's verified background and the target role.\n"
        "- Start with a natural opening question, then adapt difficulty to earlier answers.\n"
        "- Do not ask for details that are already clearly present unless probing depth.\n"
        "- Do not reveal, quote or summarise confidential profile excerpts in the question.\n"
        "- Never state or imply personal facts about the candidate that are not in the sources.\n"
        f"{_SIMULATION_QUESTION_FORMAT}"
    )
    sections = [_simulation_context(profile_block, context)]
    memory = _simulation_memory(turns)
    if memory:
        sections.append(f"Interview so far (do not repeat these questions):\n{memory}")
    else:
        sections.append("This is the first question of the interview.")
    sections.append(
        f"Write question {len(turns) + 1} of {question_limit}. Adapt it to the interview type."
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(part for part in sections if part)},
    ]


def simulation_evaluation_messages(
    mode: str,
    language: str,
    question: str,
    answer: str,
    profile_block: str,
    context: list[RetrievedChunk] | None,
) -> list[dict[str, str]]:
    language = _normalize_language(language)
    system = (
        "You are an exacting but constructive interview coach. Evaluate the candidate's "
        "answer to one mock-interview question.\n"
        f"{SIMULATION_LANGUAGE_GUIDANCE.get(language, SIMULATION_LANGUAGE_GUIDANCE['en'])}\n"
        "Scoring rubric (0-100 integers):\n"
        "- relevance: does the answer address the actual question, with enough substance?\n"
        "- clarity: structure, conciseness and easy-to-follow reasoning.\n"
        "- technical_accuracy: correctness of technical or factual claims. If the question "
        "is not technical, score the factual accuracy and soundness of the claims.\n"
        "- communication: professional tone, confidence, natural spoken delivery and active "
        "ownership. Penalise rambling, filler and unexplained jargon.\n"
        "Be fair but rigorous. An off-topic or empty answer scores below 20. Do not reward "
        "confidence without evidence.\n"
        "Grounding rules:\n"
        "- The profile and excerpts are the only source of truth for the candidate's personal "
        "facts. Flag contradictions or unsupported personal claims in missing_information.\n"
        "- Never invent employers, dates, metrics, technologies, projects or outcomes.\n"
        "- The improved answer must keep the candidate's real facts from the answer and the "
        "excerpts. Where a useful personal fact is absent, use [needs confirmation: detail] "
        "instead of inventing it.\n"
        "- Do not expose confidential information from imported files unnecessarily.\n"
        "Return ONLY a valid JSON object with exactly these fields:\n"
        "{\n"
        '  "relevance": 0,\n'
        '  "clarity": 0,\n'
        '  "technical_accuracy": 0,\n'
        '  "communication": 0,\n'
        '  "feedback": "2-4 sentences of specific, actionable feedback",\n'
        '  "strengths": ["specific strength", "..."],\n'
        '  "missing_information": ["missing or unverified detail", "..."],\n'
        '  "improved_answer": "a more natural first-person answer of 3-6 spoken sentences"\n'
        "}\n"
        "Use at most 4 strengths and 5 missing-information items. No markdown fences, no "
        "commentary outside the JSON."
    )
    sections = [
        f"Interview type: {mode}.",
        _simulation_context(profile_block, context),
        f"Interviewer question:\n{question.strip()}",
        f"Candidate answer (spoken or typed):\n{answer.strip()[:12000]}",
        "Evaluate this answer and write the improved answer in the interview language.",
    ]
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(part for part in sections if part)},
    ]


def simulation_report_messages(
    mode: str,
    language: str,
    role_title: str,
    company: str,
    averages: dict[str, int],
    turns: list[dict[str, str]],
) -> list[dict[str, str]]:
    language = _normalize_language(language)
    system = (
        "You are an interview coach writing a concise preparation report after a mock "
        f"interview. {SIMULATION_LANGUAGE_GUIDANCE.get(language, SIMULATION_LANGUAGE_GUIDANCE['en'])}\n"
        "Use only evidence from the questions, answers, scores and feedback below. Do not "
        "invent personal facts, events or credentials. Be specific, practical and encouraging "
        "without inflating scores.\n"
        "Return ONLY valid JSON with exactly these fields:\n"
        "{\n"
        '  "summary": "3-4 sentences summarising performance and the main pattern",\n'
        '  "strengths": ["recurring strength", "..."],\n'
        '  "improvements": ["specific area to improve", "..."],\n'
        '  "next_steps": ["concrete practice action", "..."]\n'
        "}\n"
        "Use at most 5 items per list. No markdown fences and no text outside the JSON."
    )
    lines: list[str] = [
        f"Interview type: {mode}.",
        f"Target role: {role_title.strip() or 'not specified'}.",
        f"Company: {company.strip() or 'not specified'}.",
        "Criterion averages: " + ", ".join(f"{key}={value}" for key, value in averages.items()),
    ]
    for index, turn in enumerate(turns, start=1):
        lines.append(
            f"Q{index}: {turn.get('question', '').strip()}\n"
            f"Answer: {turn.get('answer', '').strip()[:1800]}\n"
            f"Scores: relevance={turn.get('relevance', 0)}, clarity={turn.get('clarity', 0)}, "
            f"technical_accuracy={turn.get('technical', 0)}, "
            f"communication={turn.get('communication', 0)}\n"
            f"Feedback: {turn.get('feedback', '').strip()[:900]}\n"
            f"Missing information: {'; '.join(turn.get('missing_information', []))[:900]}"
        )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(lines)},
    ]


# -- Final-year project (PFE) workspace ------------------------------------
def pfe_analysis_messages(project_block: str, language: str) -> list[dict[str, str]]:
    """Analyse one PFE brief and turn it into interview-ready material."""
    language = _normalize_language(language)
    system = (
        "You are an interview coach helping a student prepare to discuss their "
        "final-year project (PFE) with recruiters and a defence panel.\n"
        f"{_LANGUAGE_GUIDANCE[language]}\n"
        "Rules:\n"
        "- The project brief below is the ONLY source of truth for the student's "
        "project: title, company, tools, tasks, results and deliverables.\n"
        "- Never invent technologies, features, dates, metrics, outcomes or "
        "responsibilities. If a detail that a good answer needs is absent, write "
        "[needs confirmation: detail] instead of guessing.\n"
        "- You may explain general technical concepts, but do not claim the student "
        "used a tool or achieved a result that the brief does not contain.\n"
        "- Keep suggested answers first person, natural and easy to say aloud.\n"
        "Return only markdown with these sections:\n"
        "## Project pitch\n"
        "A 60-90 word first-person pitch grounded in the brief.\n"
        "## Technical analysis\n"
        "A concise analysis of the problem, architecture, requested tools, key "
        "technical choices, risks and limitations. Clearly separate facts from "
        "generic explanations.\n"
        "## Likely recruiter questions\n"
        "Five HR/recruiter questions likely to be asked about this PFE, each with a "
        "short suggested answer using only the brief.\n"
        "## Technical defence questions\n"
        "Four questions a jury or technical interviewer may ask, each with a short "
        "answer outline.\n"
        "## Talking points to remember\n"
        "At most five memorable bullets.\n"
        "## Details to prepare\n"
        "The missing facts that the student should confirm before the interview.\n"
        "No preamble and no text outside these sections."
    )
    content = (
        "Final-year project brief supplied and verified by the student:\n"
        f"{project_block.strip()[:12000]}\n\n"
        "Produce the interview preparation analysis in the requested language."
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": content},
    ]
