from ai.prompts import (
    GROUNDING_RULES,
    answer_messages,
    context_block,
    detect_question_kind,
    pfe_analysis_messages,
    system_prompt,
)
from models.entities import RetrievedChunk


def test_system_prompt_forbids_inventing_personal_facts():
    prompt = system_prompt("fr")
    assert "ONLY source of truth" in prompt
    assert "Never invent" in prompt
    assert "[needs confirmation: detail]" in prompt
    assert "French" in prompt
    assert "natural conversational French" in prompt


def test_system_prompt_defaults_to_french_and_supports_tunisian_arabic():
    assert "French" in system_prompt("")
    assert "Tunisian Arabic" in system_prompt("ar")
    assert "do not use Modern Standard Arabic" in system_prompt("ar")


def test_system_prompt_has_specialised_profiles():
    hr = system_prompt("en", "hr")
    technical = system_prompt("en", "technical")
    project = system_prompt("en", "project")
    assert "STAR" in hr
    assert "direct definition" in technical
    assert "project context" in project
    assert "evidence priority" in GROUNDING_RULES.lower()


def test_system_prompt_demands_rich_specific_and_distinct_answers():
    prompt = system_prompt("fr", "technical")
    assert "50-90 words" in prompt
    assert "3-5 natural first-person sentences" in prompt
    assert "Compact but rich" in prompt
    assert "No redundancy" in prompt
    assert "Every question must get its own answer" in prompt
    assert "empty self-praise" in prompt
    assert "trade-offs" in prompt


def test_answer_request_asks_for_a_different_and_compact_answer():
    messages = answer_messages("Expliquez le cache Redis.", "fr")
    user = messages[-1]["content"]
    assert "differ from earlier answers" in user
    assert "3-5 natural spoken sentences" in user
    assert "50-90 words" in user
    assert "no repeated point" in user
    assert "{kind}" not in user


def test_question_kind_detection():
    assert detect_question_kind("Tell me about yourself.") == "hr"
    assert detect_question_kind("Parlez-moi de vous.") == "hr"
    assert detect_question_kind("Why this company?") == "hr"
    assert detect_question_kind("How do you design an idempotent API?") == "technical"
    assert detect_question_kind("What is async I/O in Python?") == "technical"
    assert detect_question_kind("Décrivez une migration que vous avez menée.") == "project"
    assert detect_question_kind("What is your salary expectation?") == "hr"
    assert detect_question_kind("ما هو الفرق بين HTTP و HTTPS؟") == "technical"


def test_question_kind_detection_for_reflective_questions():
    assert detect_question_kind("Quels sont vos points forts ?") == "reflective"
    assert detect_question_kind("Quel est votre principal défaut ?") == "reflective"
    assert detect_question_kind("Où vous voyez-vous dans 5 ans ?") == "reflective"
    assert detect_question_kind("Où vous voyez-vous dans dix ans ?") == "reflective"
    assert detect_question_kind("Comment vous décririez-vous ?") == "reflective"
    assert detect_question_kind("Comment gérez-vous le stress ?") == "reflective"
    assert detect_question_kind("Préférez-vous travailler seul ou en équipe ?") == "reflective"
    assert detect_question_kind("Quelles sont vos valeurs ?") == "reflective"
    assert detect_question_kind("Qu'est-ce qui vous distingue des autres ?") == "reflective"
    assert detect_question_kind("Quel est votre style de travail ?") == "reflective"
    assert detect_question_kind("Qu'attendez-vous de ce poste ?") == "reflective"
    assert detect_question_kind("Quels sont vos loisirs ?") == "reflective"
    assert detect_question_kind("What are your strengths?") == "reflective"
    assert detect_question_kind("Where do you see yourself in five years?") == "reflective"
    assert detect_question_kind("Where do you see yourself in ten years?") == "reflective"
    assert detect_question_kind("How do you handle pressure?") == "reflective"
    assert detect_question_kind("Do you prefer working alone or in a team?") == "reflective"
    assert detect_question_kind("What sets you apart from other candidates?") == "reflective"
    assert detect_question_kind("What are your hobbies?") == "reflective"
    assert detect_question_kind("ما هي نقاط قوتك؟") == "reflective"
    assert detect_question_kind("كيف تتعامل مع الضغط؟") == "reflective"
    assert detect_question_kind("ما الذي يميزك عن غيرك؟") == "reflective"


def test_reflective_prompt_makes_examples_optional():
    prompt = system_prompt("fr", "reflective")
    assert "Examples are optional" in prompt
    assert "Do not force STAR" in prompt
    assert "do not reuse an example that already appeared" in prompt


def test_grounding_rules_cover_credentials_and_metrics():
    for expected in ("employers", "education", "grades", "internships", "metrics"):
        assert expected in GROUNDING_RULES


def test_answer_messages_without_context_demands_confirmation():
    messages = answer_messages("Tell me about your degree.", "en")
    user = messages[-1]["content"]
    assert "No matching personal knowledge" in user
    assert "needs confirmation" in user
    assert "Do not invent personal details." in user


def test_answer_messages_includes_context_with_titles():
    chunk = RetrievedChunk(
        document_id="doc-1",
        filename="cv.pdf",
        text="Master's degree in Computer Science, 2020.",
        score=0.9,
        entry_id="entry-1",
        title="Education",
        category="education",
    )
    assert "cv.pdf — Education" in context_block([chunk])
    messages = answer_messages("What is your degree?", "en", context=[chunk])
    user = messages[-1]["content"]
    assert "cv.pdf — Education" in user
    assert "Master's degree" in user


def test_answer_messages_use_only_verified_profile_details():
    messages = answer_messages(
        "Tell me about your degree.",
        "en",
        profile_block="Education: ESPRIT engineering degree (verified)",
    )
    user = messages[-1]["content"]
    assert "Verified candidate details" in user
    assert "ESPRIT engineering degree" in user
    assert "No additional matching knowledge base excerpts" in user
    assert "Do not invent personal details." in user


def test_history_is_included_before_the_current_question():
    class FakeMessage:
        def __init__(self, role: str, content: str) -> None:
            self.role = role
            self.content = content

    messages = answer_messages(
        "And then?",
        "en",
        history=[FakeMessage("user", "First question"), FakeMessage("assistant", "First answer")],
    )
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert "And then?" in messages[3]["content"]


def test_pfe_analysis_prompt_stays_grounded_and_language_aware():
    messages = pfe_analysis_messages(
        "Final-year project (PFE): Smart assistant\nTools: Python, FastAPI", "fr"
    )

    system = messages[0]["content"]
    assert "ONLY source of truth" in system
    assert "[needs confirmation: detail]" in system
    assert "Never invent technologies" in system
    assert "French" in system
    assert "Smart assistant" in messages[1]["content"]
    assert "Likely recruiter questions" in system
