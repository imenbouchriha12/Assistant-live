from config.settings import SettingsManager
from database.connection import Database
from database.repositories import DocumentRepository, KnowledgeEntryRepository
from services.knowledge_service import KnowledgeService
from services.profile_service import ProfileService
from models.entities import KnowledgeEntry


def _profile(tmp_path):
    db = Database(tmp_path / "profile.db")
    db.initialize()
    settings = SettingsManager(tmp_path / "settings.json")
    knowledge = KnowledgeService(
        DocumentRepository(db),
        KnowledgeEntryRepository(db),
        settings,
        persist_dir=tmp_path / "chroma",
    )
    return ProfileService(settings, knowledge), knowledge, db


def test_completion_tracks_required_fields(tmp_path):
    profile, _knowledge, db = _profile(tmp_path)
    try:
        assert profile.completion() == 0
        assert "full_name" in profile.missing_fields()
        assert "cv" in profile.missing_fields()

        completion = profile.save(
            {
                "full_name": "Amine Benali",
                "headline": "Senior Python Engineer",
                "location": "Paris, France",
            }
        )
        assert completion == 33

        profile.set_cv("C:/cv/amine.txt", "amine.txt")
        assert profile.has_cv()
        assert "cv" not in profile.missing_fields()
        assert profile.completion() == 44
    finally:
        db.close_all()


def test_save_syncs_profile_sections_to_knowledge(tmp_path):
    profile, knowledge, db = _profile(tmp_path)
    try:
        profile.save(
            {
                "skills": "Python, FastAPI, PostgreSQL",
                "education": "Master's degree in Software Engineering",
                "experience": "Led a Django to FastAPI migration.",
                "summary": "I build reliable backend platforms.",
            }
        )

        entries = {entry.title: entry for entry in knowledge.list_entries()}
        assert "Technical skills" in entries
        assert entries["Technical skills"].category == "technical_skills"
        assert "Education & training" in entries
        assert "Professional experience" in entries
        assert entries["Professional experience"].category == "professional_projects"
        assert "Professional summary" in entries

        profile.save({"skills": "Python, FastAPI, Kubernetes"})
        updated = {entry.title: entry for entry in knowledge.list_entries()}
        assert updated["Technical skills"].content == "Python, FastAPI, Kubernetes"
        assert "Professional experience" in updated
    finally:
        db.close_all()


def test_clearing_a_field_removes_its_synced_entry(tmp_path):
    profile, knowledge, db = _profile(tmp_path)
    try:
        profile.save({"skills": "Python, FastAPI", "experience": "Built APIs."})
        assert len(knowledge.list_entries()) == 2

        profile.save({"skills": "", "experience": "Built APIs."})
        titles = {entry.title for entry in knowledge.list_entries()}
        assert "Technical skills" not in titles
        assert "Professional experience" in titles
    finally:
        db.close_all()


def test_initial_profile_is_seeded_once_as_unverified(tmp_path):
    profile, knowledge, db = _profile(tmp_path)
    try:
        assert profile.ensure_initial_profile() is True
        assert profile.ensure_initial_profile() is False

        values = profile.get()
        assert "ESPRIT" in values["education"]
        assert "TWIN" in values["education"]
        assert "Banque de Tunisie" in values["experience"]
        assert "CodeBox" in values["experience"]
        assert "Tuntale Interactive" in values["experience"]
        assert "Banque UIB" in values["experience"]
        assert "Generative AI" in values["skills"]
        assert profile.verified_values() == {}
        assert profile.verified_block() == ""

        synced = {entry.title: entry for entry in knowledge.list_entries()}
        assert set(synced) == {
            "Technical skills",
            "Education & training",
            "Professional experience",
            "Professional summary",
        }
        assert all(entry.meta.get("verified") is False for entry in synced.values())
        assert all(
            not knowledge.is_entry_verified(entry) for entry in synced.values()
        )
    finally:
        db.close_all()


def test_verification_controls_what_enters_the_prompt(tmp_path):
    profile, knowledge, db = _profile(tmp_path)
    try:
        profile.save(
            {
                "full_name": "Amine Benali",
                "headline": "Final-year software engineering student",
                "skills": "Python, FastAPI",
                "experience": "Built banking APIs.",
            },
            verified={"full_name": True, "headline": True, "skills": True},
        )
        values = profile.verified_values()
        assert values["full_name"] == "Amine Benali"
        assert values["skills"] == "Python, FastAPI"
        assert "experience" not in values
        block = profile.verified_block()
        assert "Amine Benali" in block
        assert "Built banking APIs" not in block

        skills_entry = next(
            entry
            for entry in knowledge.list_entries()
            if entry.title == "Technical skills"
        )
        experience_entry = next(
            entry
            for entry in knowledge.list_entries()
            if entry.title == "Professional experience"
        )
        assert knowledge.is_entry_verified(skills_entry) is True
        assert knowledge.is_entry_verified(experience_entry) is False
        assert "Python" in knowledge.search_verified("Python FastAPI")[0].text
        assert not any(
            hit.entry_id == experience_entry.id
            for hit in knowledge.search_verified("banking APIs")
        )

        profile.save(
            {
                "full_name": "Amine Benali",
                "headline": "Final-year software engineering student",
                "skills": "Python, FastAPI",
                "experience": "Built banking APIs.",
            },
            verified={"full_name": True, "headline": True},
        )
        assert "skills" not in profile.verified_values()
    finally:
        db.close_all()


def test_import_suggestions_never_overwrite_verified_fields(tmp_path):
    profile, _knowledge, db = _profile(tmp_path)
    try:
        profile.save(
            {"skills": "Verified Python", "experience": "Verified internship."},
            verified={"skills": True},
        )
        entries = [
            KnowledgeEntry(
                id="e1",
                category="technical_skills",
                title="Skills",
                content="Imported Java, Spring",
            ),
            KnowledgeEntry(
                id="e2",
                category="professional_projects",
                title="Experience",
                content="Imported web banking platform.",
            ),
            KnowledgeEntry(
                id="e3",
                category="education",
                title="Education",
                content="Imported ESPRIT engineering degree.",
            ),
        ]
        result = profile.apply_import(
            entries,
            source_label="cv.pdf",
            source_url="https://github.com/example",
            link_field="github_url",
        )

        values = profile.get()
        assert values["skills"] == "Verified Python"
        assert "Verified internship." in values["experience"]
        assert "Imported web banking platform." in values["experience"]
        assert values["education"] == "Imported ESPRIT engineering degree."
        assert values["github_url"] == "https://github.com/example"
        assert set(result.updated) == {"experience", "education", "github_url"}
        assert result.kept == ["skills"]
        verification = profile.verification()
        assert verification["skills"] is True
        assert verification["experience"] is False
        assert verification["education"] is False
        assert verification["github_url"] is False
        assert profile.sources()["experience"] == "cv.pdf"
    finally:
        db.close_all()
