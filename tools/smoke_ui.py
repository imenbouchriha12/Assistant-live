"""Offscreen UI smoke test: seeds demo data and captures screenshots.

Run with:  py tools/smoke_ui.py
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / ".smoke_data"
SHOTS = ROOT / "screenshots"

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["INTERVIEW_COPILOT_DATA_DIR"] = str(DATA_DIR)

sys.path.insert(0, str(ROOT))

if DATA_DIR.exists():
    shutil.rmtree(DATA_DIR)
SHOTS.mkdir(exist_ok=True)

from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.application import create_application  # noqa: E402
from config import paths  # noqa: E402
from core.logging_setup import setup_logging  # noqa: E402
from models.entities import SimulationTurn, utc_now_iso  # noqa: E402
from services.container import ServiceContainer  # noqa: E402
from services.simulation_service import SimulationReport  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402

CV_TEXT = """\
AMINE BENALI — SENIOR PYTHON ENGINEER
Paris, France | 8 years of experience

EXPERIENCE
Acme SaaS (2021 - present) — Lead Backend Engineer
- Migrated a Django monolith to FastAPI microservices serving 2M requests/day.
- Cut p95 latency from 820ms to 240ms with async SQLAlchemy, Redis caching and Kafka pipelines.
- Mentored 6 engineers, introduced trunk-based development and contract tests.

Beta Labs (2018 - 2021) — Python Developer
- Built a document ingestion platform (PDF/DOCX) with Celery workers and Elasticsearch.
- Implemented role-based access control and audit logging for a regulated fintech client.

SKILLS
Python, FastAPI, asyncio, PostgreSQL, Redis, Kafka, Docker, Kubernetes, AWS, CI/CD.
"""

ANSWER_FR = """\
Voici une réponse structurée pour votre entretien.

**Expérience clé**
- Migration d'un monolithe Django vers des microservices **FastAPI** (2M req/jour).
- Latence p95 réduite de **820 ms à 240 ms** grâce à l'asynchronisme, Redis et Kafka.
- Mentorat de 6 ingénieurs et mise en place de tests de contrat.

**Points à mettre en avant**
1. La maîtrise de `asyncio` et des goulots d'étranglement I/O.
2. La conduite du changement (trunk-based development).
3. Le suivi rigoureux des métriques de performance.
"""

ANSWER_FR_2 = """\
Une bonne réponse suit la méthode **STAR** :

- **Situation** : plateforme d'ingestion documentaire chez Beta Labs.
- **Tâche** : traiter des PDF volumineux sans bloquer les utilisateurs.
- **Action** : file Celery, découpage des fichiers, workers dédiés, journalisation.
- **Résultat** : 12k documents/jour ingérés, taux d'échec sous 0,5 %.
"""


def load_fonts() -> None:
    """The offscreen platform has no system font database; register TTFs."""
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in ("segoeui.ttf", "segoeuib.ttf", "segoeuisl.ttf", "segoeuii.ttf"):
        QFontDatabase.addApplicationFont(str(fonts_dir / name))
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        app.setFont(QFont("Segoe UI", 10))


def seed_knowledge(services: ServiceContainer) -> None:
    entries = (
        dict(
            category="education",
            title="Master — Software Engineering",
            content=(
                "Master's degree in Software Engineering, University of Paris-Saclay "
                "(2016–2018). Coursework: distributed systems, databases, machine learning."
            ),
            tags=["Education", "Paris-Saclay"],
        ),
        dict(
            category="internships",
            title="Backend intern — Fintech startup",
            content=(
                "Six-month internship at a Paris fintech: built a reconciliation service in "
                "Python, automated daily reports and reduced manual checks from 3 hours to 10 minutes."
            ),
            tags=["Internship", "Python", "Fintech"],
        ),
        dict(
            category="academic_projects",
            title="Distributed cache — university project",
            content=(
                "Designed a consistent-hashing cache in Python with replication and failover. "
                "Benchmarked throughput and documented the trade-offs between consistency and latency."
            ),
            tags=["Distributed systems", "Python"],
        ),
        dict(
            category="ai_ml",
            title="Document classification with scikit-learn",
            content=(
                "Built a TF-IDF + linear SVM pipeline to classify support tickets, reaching "
                "0.89 macro F1 on a labelled dataset. Added error analysis and model cards."
            ),
            tags=["Machine learning", "NLP", "scikit-learn"],
        ),
        dict(
            category="software_engineering",
            title="Engineering practices",
            content=(
                "Contract-first APIs, trunk-based development, code review, automated tests, "
                "observability with structured logs, metrics and traces, and blameless postmortems."
            ),
            tags=["Architecture", "Quality", "Observability"],
        ),
        dict(
            category="motivation",
            title="Why this role",
            content=(
                "I want to own reliable backend platforms end to end, mentor engineers and "
                "work on products with measurable user impact in an international team."
            ),
            tags=["Motivation", "Career"],
        ),
        dict(
            category="professional_projects",
            title="Recruiting platform migration",
            content=(
                "Led the migration of a Django monolith to FastAPI services: async SQLAlchemy, "
                "Redis caching, Kafka pipelines, contract tests and a zero-downtime cutover."
            ),
            tags=["FastAPI", "Migration", "Kafka"],
        ),
        dict(
            category="hr_questions",
            title="Parlez-moi de vous.",
            content=(
                "Ingénieur Python avec huit ans d'expérience, spécialisé dans les API et les "
                "systèmes distribués. J'ai dirigé des migrations à fort trafic et mentoré des équipes."
            ),
            tags=["Présentation", "Expérience"],
            alternative_questions=[
                "Présentez-vous.",
                "Tell me about yourself.",
                "Can you introduce yourself?",
            ],
            language="fr",
            difficulty="beginner",
        ),
        dict(
            category="hr_questions",
            title="Pourquoi notre entreprise ?",
            content=(
                "Votre produit et votre culture d'ingénierie correspondent à ce que je recherche : "
                "des défis techniques concrets, de l'autonomie et un impact mesurable."
            ),
            tags=["Motivation", "Culture"],
            alternative_questions=["Pourquoi ce poste ?", "Why do you want to join us?"],
            language="fr",
            difficulty="intermediate",
        ),
        dict(
            category="technical_questions",
            title="Comment concevez-vous une API idempotente ?",
            content=(
                "Je définis un contrat OpenAPI, des clés d'idempotence pour les écritures, "
                "des codes d'erreur stables, des tests de contrat et une observabilité complète."
            ),
            tags=["API", "FastAPI", "Reliability"],
            alternative_questions=[
                "How do you design idempotent APIs?",
                "Comment garantir l'idempotence d'une API ?",
            ],
            language="fr",
            difficulty="advanced",
        ),
    )
    for item in entries:
        services.knowledge.create_entry(**item)


def seed(services: ServiceContainer) -> None:
    services.app_settings.set_language("fr")
    services.app_settings.set_api_key("xai-demo-key-1234567890abcdef")
    services.app_settings.update(
        {"stt.language": "auto", "stt.diarize": True}
    )

    sample = paths.data_dir() / "cv_amine_benali.txt"
    sample.write_text(CV_TEXT, encoding="utf-8")
    services.knowledge.ingest_file(sample)
    services.profile.save(
        {
            "full_name": "Amine Benali",
            "headline": "Senior Python Engineer",
            "location": "Paris, France",
            "portfolio_url": "https://amine.example.com",
            "github_url": "https://github.com/amine-benali",
            "skills": "Python, FastAPI, asyncio, PostgreSQL, Redis, Kafka, Docker, Kubernetes",
            "education": "Master's degree in Software Engineering, University of Paris-Saclay (2016–2018)",
            "experience": (
                "Lead Backend Engineer at Acme SaaS (2021–present): migrated a Django monolith "
                "to FastAPI microservices, cut p95 latency from 820ms to 240ms and mentored 6 engineers."
            ),
            "summary": (
                "I am a senior Python engineer focused on reliable APIs, distributed systems "
                "and mentoring small teams."
            ),
        }
    )
    services.profile.set_cv(str(sample), sample.name)

    seed_knowledge(services)

    session = services.copilot.create_session("fr")
    services.session_repo.update(
        session.id, title="Entretien Senior Python — Acme", company="Acme", role_title="Lead Backend"
    )
    services.message_repo.add(
        session.id,
        "user",
        "Pouvez-vous détailler une migration technique que vous avez menée ?",
    )
    services.message_repo.add(
        session.id,
        "assistant",
        ANSWER_FR,
        {
            "sources": ["cv_amine_benali.txt"],
            "answer_source": "cv",
            "confidence": 0.64,
            "topic": "projects",
            "matched_question": "Pouvez-vous détailler une migration technique que vous avez menée ?",
        },
    )
    services.message_repo.add(
        session.id,
        "user",
        "Comment structurez-vous votre réponse pour une question comportementale ?",
    )
    services.message_repo.add(
        session.id,
        "assistant",
        ANSWER_FR_2,
        {
            "sources": ["Recruiting platform migration"],
            "answer_source": "portfolio",
            "confidence": 0.57,
            "topic": "behavioral",
            "follow_up": True,
        },
    )
    services.message_repo.add(
        session.id,
        "user",
        "Quel est votre salaire actuel ?",
    )
    services.message_repo.add(
        session.id,
        "assistant",
        (
            "Cette information n'est pas présente dans votre base de connaissances. "
            "Ajoutez votre fourchette salariale avant l'entretien : "
            "[needs confirmation: salaire actuel]."
        ),
        {
            "sources": [],
            "needs_confirmation": True,
            "answer_source": "ai",
            "confidence": 0.0,
            "topic": "availability",
        },
    )
    services.message_repo.add(
        session.id,
        "user",
        "Parlez-moi de vous.",
    )
    services.message_repo.add(
        session.id,
        "assistant",
        (
            "Ingénieur Python avec huit ans d'expérience, spécialisé dans les API et les "
            "systèmes distribués. J'ai dirigé des migrations à fort trafic et mentoré des équipes."
        ),
        {
            "sources": ["Parlez-moi de vous."],
            "answer_source": "saved_qa",
            "confidence": 1.0,
            "match_confidence": 1.0,
            "topic": "introduction",
            "matched_question": "Tell me about yourself.",
            "match_exact": True,
        },
    )
    services.transcript_repo.add(
        session.id,
        "Can you walk me through a challenging migration you led, and what made it difficult?",
        speaker=1,
    )
    services.transcript_repo.add(
        session.id,
        "How did you measure the impact of that migration on latency and reliability?",
        speaker=0,
    )
    services.transcript_repo.add(
        session.id,
        "What would you do differently if you had to run it again?",
        speaker=1,
    )

    older = services.copilot.create_session("en")
    services.session_repo.update(
        older.id, title="Interview Data Engineer — Beta Labs", company="Beta Labs"
    )
    services.message_repo.add(
        older.id, "user", "How would you design an idempotent ingestion pipeline?"
    )
    services.message_repo.add(
        older.id,
        "assistant",
        "Use deterministic keys, deduplicate at the sink, and track offsets per partition.",
    )

    completed = services.simulation.create_run(
        "hr", "fr", "Senior Backend Engineer", "Acme", 4
    )
    for index, (question, answer, score) in enumerate(
        (
            (
                "Parlez-moi de vous en deux minutes.",
                "Ingénieur Python senior, spécialisé dans les API et les systèmes distribués. "
                "J'ai dirigé une migration Django vers FastAPI et mentoré six ingénieurs.",
                84,
            ),
            (
                "Pourquoi ce poste chez Acme ?",
                "Votre plateforme et votre culture d'ingénierie correspondent à ce que je "
                "recherche : des défis techniques concrets et un impact mesurable.",
                78,
            ),
        ),
        start=1,
    ):
        services.simulation_repo.add_turn(
            completed.id,
            position=index,
            question=question,
            answer=answer,
            answer_source="microphone",
            relevance=score,
            clarity=score - 3,
            technical=score - 1,
            communication=score + 2,
            feedback="Réponse claire et concrète. Ajoutez un résultat chiffré plus tôt.",
            improved_answer=(
                "Je suis ingénieur Python senior avec huit ans d'expérience. "
                "J'ai dirigé une migration Django vers FastAPI qui a réduit la latence p95 "
                "de 820 ms à 240 ms, puis mentoré six ingénieurs."
            ),
            missing_information=["Mesure de l'impact sur les erreurs"],
            strengths=["Exemple concret", "Structure claire"],
            saved_entry_id="smoke-qa-entry",
        )
    report = SimulationReport(
        overall=80,
        relevance=81,
        clarity=79,
        technical=80,
        communication=82,
        summary=(
            "Vos réponses sont structurées et ancrées dans vos expériences. "
            "Chiffrez les résultats plus tôt et reliez chaque exemple au poste visé."
        ),
        strengths=["Exemples concrets", "Fil conducteur clair"],
        improvements=["Quantifier les résultats", "Raccourcir les introductions"],
        next_steps=[
            "Préparer trois histoires STAR",
            "Rejouer une simulation technique",
            "Relire les réponses enregistrées dans Q&R",
        ],
        questions_count=2,
    )
    services.simulation_repo.complete(completed.id, report.to_dict())
    services.simulation.create_run("technical", "fr", "Lead Backend", "Acme", 6)


def snap(window: MainWindow, name: str) -> None:
    QTest.qWait(750)
    path = SHOTS / f"{name}.png"
    window.grab().save(str(path))
    print(f"  saved {path.relative_to(ROOT)}")


def main() -> int:
    setup_logging("WARNING")
    app = create_application(sys.argv)
    load_fonts()
    services = ServiceContainer()
    try:
        seed(services)
        window = MainWindow(services)
        window.resize(1320, 860)
        window.show()
        QTest.qWait(300)

        window.navigate("dashboard")
        snap(window, "00_dashboard_fr")
        window.navigate("profile")
        snap(window, "23_profile_fr")

        sessions = services.copilot.list_sessions("")
        main_session = next(s for s in sessions if "Acme" in s.title)
        window.copilot_page.load_session(main_session.id)
        print("Capturing screenshots...")
        snap(window, "01_copilot_fr")

        chat_bar = window.copilot_page.chat.verticalScrollBar()
        chat_bar.setValue(0)
        snap(window, "21_copilot_badges_fr")
        chat_bar.setValue(chat_bar.maximum())

        panel = window.copilot_page.transcript
        panel.set_recording(True)
        panel.set_state("live", 42.0)
        panel.set_level(0.62)
        panel.set_partial(
            "Pouvez-vous me parler de la migration que vous avez dirigée chez Acme…",
            speaker=0,
        )
        snap(window, "19_copilot_live_fr")
        panel.set_recording(False)
        panel.set_state("idle")
        panel.set_level(0.0)

        async def fake_auto_answer(
            session_id, language=None, on_delta=None, question=None, analysis=None
        ):
            await asyncio.sleep(0.25)
            prompt = analysis.text if analysis is not None else (question or "")
            text = f"Réponse simulée pour : {prompt}"
            if on_delta is not None:
                on_delta(text[:14])
                await asyncio.sleep(0.05)
                on_delta(text[14:])
            return services.message_repo.add(
                session_id,
                "assistant",
                text,
                {
                    "answer_source": "cv",
                    "confidence": 0.61,
                    "topic": analysis.topic if analysis is not None else "general",
                    "auto": True,
                },
            )

        copilot = window.copilot_page
        original_auto = services.copilot.auto_answer_stream
        services.copilot.auto_answer_stream = fake_auto_answer
        first = services.question_engine.analyze(
            "Parlez-moi de votre migration FastAPI."
        )
        second = services.question_engine.analyze(
            "Quel est votre plus grand projet ?"
        )
        assert first is not None and second is not None
        copilot._auto_answer(first)  # noqa: SLF001 - smoke harness
        QTest.qWait(80)
        copilot._auto_answer(second)  # noqa: SLF001 - smoke harness
        for _ in range(80):
            if copilot._auto_handle is None:  # noqa: SLF001 - smoke harness
                break
            QTest.qWait(50)
        assert copilot._auto_handle is None, "auto answer did not finish"  # noqa: SLF001
        assert copilot.chat._entries[-2].content == second.text  # noqa: SLF001
        assert copilot.chat._entries[-1].role == "assistant"  # noqa: SLF001
        assert "simulée pour" in copilot.chat._entries[-1].content  # noqa: SLF001
        assert copilot.chat._entries[-1].meta["answer_source"] == "cv"  # noqa: SLF001
        snap(window, "22_copilot_auto_answer_fr")
        services.copilot.auto_answer_stream = original_auto

        window.navigate("knowledge")
        snap(window, "02_knowledge_fr")

        page = window.knowledge_page
        page.scope_control.set_current("documents", emit=True)
        QTest.qWait(250)
        assert page.table.rowCount() >= 1, "documents scope did not list imported files"
        snap(window, "24_knowledge_documents_fr")
        page.scope_control.set_current("all", emit=True)
        QTest.qWait(200)
        page.search_edit.setText("migration FastAPI performance")
        QTest.qWait(450)
        for _ in range(100):
            if page._search_task is None:  # noqa: SLF001 - smoke harness
                break
            QTest.qWait(50)
        assert page.table.rowCount() > 0, "semantic knowledge search returned no rows"
        print(f"  semantic search rows: {page.table.rowCount()}")
        snap(window, "10_knowledge_search_fr")
        page.search_edit.clear()
        QTest.qWait(150)

        from ui.dialogs.knowledge import (  # noqa: PLC0415 - smoke-only
            EntryEditorDialog,
            EntryPreviewDialog,
            UrlImportDialog,
        )

        entry = services.knowledge.list_entries("professional_projects")[0]
        preview = EntryPreviewDialog(window, services.i18n, entry, 0.87)
        preview.show()
        QTest.qWait(200)
        preview.grab().save(str(SHOTS / "11_knowledge_preview_fr.png"))
        preview.close()

        editor = EntryEditorDialog(
            window, services.i18n, services.knowledge, default_category="technical_questions"
        )
        editor.show()
        QTest.qWait(200)
        editor.grab().save(str(SHOTS / "12_knowledge_editor_fr.png"))
        editor.close()

        url_dialog = UrlImportDialog(window, services.i18n)
        url_dialog.show()
        QTest.qWait(200)
        url_dialog.grab().save(str(SHOTS / "13_knowledge_url_fr.png"))
        url_dialog.close()
        print("  captured knowledge dialogs")

        window.navigate("qa")
        qa_page = window.qa_page
        for _ in range(100):
            if qa_page._search_task is None:  # noqa: SLF001 - smoke harness
                break
            QTest.qWait(50)
        assert qa_page.table.rowCount() >= 3, "Q&A page did not list prepared answers"
        print(f"  Q&A rows: {qa_page.table.rowCount()}")
        snap(window, "14_qa_fr")

        qa_page.search_edit.setText("presentez")
        QTest.qWait(500)
        for _ in range(100):
            if qa_page._search_task is None:  # noqa: SLF001 - smoke harness
                break
            QTest.qWait(50)
        assert qa_page.table.rowCount() > 0, "Q&A search returned no rows"
        snap(window, "15_qa_search_fr")
        qa_page.search_edit.clear()
        QTest.qWait(250)

        from ui.dialogs.qa import QADialog, QAPreviewDialog  # noqa: PLC0415 - smoke-only

        qa_entry = services.knowledge.list_questions()[0]
        qa_preview = QAPreviewDialog(window, services.i18n, qa_entry, 0.92)
        qa_preview.show()
        QTest.qWait(200)
        qa_preview.grab().save(str(SHOTS / "16_qa_preview_fr.png"))
        qa_preview.close()

        qa_editor = QADialog(window, services.i18n, services.knowledge)
        qa_editor.show()
        QTest.qWait(200)
        qa_editor.grab().save(str(SHOTS / "17_qa_editor_fr.png"))
        qa_editor.close()
        print("  captured Q&A dialogs")

        from ui.dialogs.practice import PracticeDialog  # noqa: PLC0415 - smoke-only

        practice = PracticeDialog(
            window, services.i18n, services.knowledge.list_questions()
        )
        practice.show()
        QTest.qWait(200)
        practice.grab().save(str(SHOTS / "25_practice_question_fr.png"))
        practice._reveal()  # noqa: SLF001 - smoke harness
        QTest.qWait(250)
        practice.grab().save(str(SHOTS / "26_practice_answer_fr.png"))
        practice.close()
        print("  captured practice dialog")

        window.navigate("pfe")
        project = services.pfe.save_project(
            title="Assistant d'entretien intelligent",
            tools="Python, PySide6, FastAPI, PostgreSQL",
            company="ESPRIT",
            year="2025-2026",
            context=(
                "Aider les candidats à répondre en direct aux questions d'entretien "
                "à partir de leurs informations vérifiées."
            ),
            role="Conception de l'architecture, API FastAPI et interface desktop.",
            results="Prototype fonctionnel testé lors de la soutenance.",
        )
        entry = services.knowledge.get_entry(project.entry_id)
        meta = dict(entry.meta)
        meta["analysis"] = (
            "## Project pitch\n"
            "J'ai conçu un assistant d'entretien qui s'appuie sur une base de "
            "connaissances personnelle vérifiée pour proposer des réponses ancrées.\n\n"
            "## Technical analysis\n"
            "L'architecture combine PySide6, une API FastAPI et PostgreSQL. "
            "La récupération sémantique reste entièrement locale.\n\n"
            "## Likely recruiter questions\n"
            "1. Pourquoi ce sujet ? — Pour éviter les réponses inventées.\n"
            "2. Quel était votre rôle ? — Architecture et développement.\n\n"
            "## Technical defence questions\n"
            "1. Comment garantissez-vous l'ancrage des réponses ?\n"
            "2. Quelles sont les limites du prototype ?\n\n"
            "## Talking points to remember\n"
            "- Faits vérifiés uniquement\n"
            "- Récupération locale\n"
            "- Prototype soutenu"
        )
        meta["analysis_at"] = utc_now_iso()
        meta["analysis_language"] = "fr"
        services.knowledge.set_entry_meta(project.entry_id, meta)
        pfe_page = window.pfe_page
        pfe_page.reload()
        QTest.qWait(300)
        assert pfe_page.table.rowCount() == 1, "PFE subject was not listed"
        snap(window, "40_pfe_fr")

        from ui.dialogs.pfe import PfeDetailDialog, PfeEditorDialog  # noqa: PLC0415

        detail = PfeDetailDialog(
            window,
            services.i18n,
            services.pfe.get_project(project.entry_id),
            start_tab=1,
        )
        detail.show()
        QTest.qWait(250)
        detail.grab().save(str(SHOTS / "41_pfe_detail_fr.png"))
        detail.close()

        editor = PfeEditorDialog(
            window,
            services.i18n,
            services.pfe,
            project=services.pfe.get_project(project.entry_id),
        )
        editor.show()
        QTest.qWait(250)
        editor.grab().save(str(SHOTS / "42_pfe_editor_fr.png"))
        editor.close()
        print("  captured PFE page and dialogs")

        window.navigate("history")
        snap(window, "03_history_fr")

        window.navigate("settings")
        snap(window, "04_settings_fr")

        from PySide6.QtWidgets import QScrollArea  # noqa: PLC0415 - smoke-only

        settings_scroll = window.settings_page.findChild(QScrollArea)
        settings_scroll.ensureWidgetVisible(window.settings_page.stt_language_combo, 40, 220)
        snap(window, "20_settings_stt_fr")
        settings_scroll.ensureWidgetVisible(
            window.settings_page.auto_answer_toggle, 60, 240
        )
        snap(window, "27_settings_privacy_fr")
        settings_scroll.verticalScrollBar().setValue(0)

        from ui.dialogs.shortcuts import ShortcutDialog  # noqa: PLC0415 - smoke-only

        shortcut_dialog = ShortcutDialog(
            window,
            services.i18n,
            [
                ("Ctrl+1", "Tableau de bord"),
                ("Ctrl+2", "Mon profil"),
                ("Ctrl+3", "Base de connaissances"),
                ("Ctrl+4", "Préparation d'entretien"),
                ("Ctrl+5", "Projet de fin d'études"),
                ("Ctrl+6", "Assistant en direct"),
                ("Ctrl+7", "Simulation d'entretien"),
                ("Ctrl+8", "Paramètres"),
                ("Ctrl+K", "Rechercher sur la page courante"),
                ("Ctrl+P", "Démarrer ou arrêter la transcription"),
                ("F1", "Afficher les raccourcis"),
            ],
        )
        shortcut_dialog.show()
        QTest.qWait(200)
        shortcut_dialog.grab().save(str(SHOTS / "28_shortcuts_fr.png"))
        shortcut_dialog.close()

        window.navigate("simulation")
        simulation = window.simulation_page
        simulation._select_mode("technical")  # noqa: SLF001 - smoke harness
        simulation.language_control.set_current("fr", emit=False)
        simulation.role_edit.setText("Lead Backend")
        simulation.company_edit.setText("Acme")
        simulation.question_spin.setValue(6)
        QTest.qWait(250)
        assert len(simulation._recent_rows) >= 2, "recent simulations were not listed"  # noqa: SLF001
        snap(window, "31_simulation_setup_fr")

        async def fake_sim_question(run, turns):
            await asyncio.sleep(0.05)
            return (
                "Comment avez-vous mesuré l'impact de la migration FastAPI "
                "sur la latence et la fiabilité ?"
            )

        async def fake_sim_submit(
            run, question, answer, answer_source, prior_turns, save_to_memory=True
        ):
            await asyncio.sleep(0.05)
            return SimulationTurn(
                id="smoke-turn",
                run_id=run.id,
                position=len(prior_turns) + 1,
                question=question,
                answer=answer,
                answer_source=answer_source,
                relevance=86,
                clarity=79,
                technical=83,
                communication=88,
                feedback=(
                    "Réponse solide et concrète. Citez la métrique de fiabilité "
                    "avant de conclure."
                ),
                improved_answer=(
                    "J'ai instrumenté la migration avec des tableaux de bord "
                    "p95/p99 et un suivi du taux d'erreur. La latence p95 est passée "
                    "de 820 ms à 240 ms, sans augmentation des erreurs."
                ),
                missing_information=["Taux d'erreur avant migration"],
                strengths=["Métriques précises", "Structure claire"],
                saved_entry_id="smoke-qa-entry",
            )

        async def fake_sim_report(run, turns):
            await asyncio.sleep(0.05)
            return SimulationReport(
                overall=82,
                relevance=84,
                clarity=80,
                technical=83,
                communication=85,
                summary=(
                    "Vos réponses sont bien structurées et appuyées par des exemples "
                    "concrets. Placez les résultats chiffrés plus tôt pour renforcer "
                    "l'impact de chaque réponse."
                ),
                strengths=["Exemples concrets", "Bonne maîtrise technique"],
                improvements=["Chiffrer dès l'introduction", "Réduire les digressions"],
                next_steps=[
                    "Préparer trois histoires STAR",
                    "Rejouer cette simulation en anglais",
                ],
                questions_count=1,
            )

        original_question = services.simulation.next_question
        original_submit = services.simulation.submit_answer
        original_report = services.simulation.generate_report
        services.simulation.next_question = fake_sim_question
        services.simulation.submit_answer = fake_sim_submit
        services.simulation.generate_report = fake_sim_report
        try:
            active_run = next(
                run for run in services.simulation.list_runs() if not run.completed
            )
            simulation._adopt_run(active_run, [])  # noqa: SLF001 - smoke harness
            for _ in range(100):
                if simulation._question_task is None:  # noqa: SLF001
                    break
                QTest.qWait(50)
            assert simulation._question, "simulation question was not prepared"  # noqa: SLF001
            simulation.answer_edit.setPlainText(
                "J'ai suivi la latence p95 et le taux d'erreur avant et après "
                "la migration, avec des tableaux de bord et des alertes."
            )
            QTest.qWait(150)
            snap(window, "32_simulation_question_fr")
            simulation._submit_answer()  # noqa: SLF001 - smoke harness
            for _ in range(100):
                if simulation._answer_task is None:  # noqa: SLF001
                    break
                QTest.qWait(50)
            assert len(simulation._turns) == 1, "simulation answer was not evaluated"  # noqa: SLF001
            assert simulation._score_rows["relevance"].value.text() == "86"  # noqa: SLF001
            snap(window, "33_simulation_feedback_fr")

            simulation._generate_report()  # noqa: SLF001 - smoke harness
            for _ in range(100):
                if simulation._report_task is None:  # noqa: SLF001
                    break
                QTest.qWait(50)
            assert simulation.stack.currentWidget() is simulation.report_view
            assert simulation.report_overall.text() == "82"
            snap(window, "34_simulation_report_fr")
            simulation._copy_report()  # noqa: SLF001 - smoke harness
            clipboard_text = QApplication.clipboard().text()
            assert clipboard_text.strip(), "report copy produced no text"
            print(f"  report clipboard: {clipboard_text.splitlines()[0]!r}")
            simulation._new_simulation()  # noqa: SLF001 - smoke harness
            QTest.qWait(200)
            snap(window, "35_simulation_recent_fr")
        finally:
            services.simulation.next_question = original_question
            services.simulation.submit_answer = original_submit
            services.simulation.generate_report = original_report

        window.resize(1040, 720)
        window.navigate("dashboard")
        snap(window, "30_dashboard_compact_fr")
        window.navigate("simulation")
        snap(window, "36_simulation_compact_fr")
        window.navigate("copilot")
        snap(window, "05_copilot_compact")

        window.resize(1000, 660)
        snap(window, "09_copilot_min_window")
        window.navigate("simulation")
        snap(window, "37_simulation_min_fr")

        window.resize(1320, 860)
        window._apply_language("ar", persist=False)  # noqa: SLF001 - smoke harness
        window.copilot_page.load_session(main_session.id)
        snap(window, "06_copilot_ar_rtl")

        window.navigate("knowledge")
        snap(window, "07_knowledge_ar_rtl")

        window.navigate("qa")
        for _ in range(100):
            if window.qa_page._search_task is None:  # noqa: SLF001 - smoke harness
                break
            QTest.qWait(50)
        snap(window, "18_qa_ar_rtl")

        window.navigate("pfe")
        snap(window, "43_pfe_ar_rtl")

        window.navigate("dashboard")
        snap(window, "29_dashboard_ar_rtl")

        window.navigate("simulation")
        snap(window, "38_simulation_ar_rtl")
        completed_run = next(
            run for run in services.simulation.list_runs() if run.completed
        )
        simulation._open_run(completed_run.id)  # noqa: SLF001 - smoke harness
        QTest.qWait(250)
        snap(window, "39_simulation_report_ar_rtl")
        simulation._new_simulation()  # noqa: SLF001 - smoke harness

        window._apply_language("en", persist=False)  # noqa: SLF001 - smoke harness
        services.app_settings.set_api_key(None)
        window.copilot_page.new_session()
        window.navigate("copilot")
        snap(window, "08_copilot_en_setup")

        window.close()
    finally:
        services.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
