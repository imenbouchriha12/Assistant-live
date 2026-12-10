import base64

import httpx
import pytest

from config.settings import SettingsManager
from core.exceptions import DuplicateQuestionError, ValidationError
from database.connection import Database
from database.repositories import DocumentRepository, KnowledgeEntryRepository
from knowledge_base.extractor import extract_entries, extract_qa_pairs
from knowledge_base.parsers import KnowledgeBaseError, parse_document
from knowledge_base.url_importer import (
    UrlContent,
    detect_url_kind,
    fetch_url,
    normalize_url,
)
from services.knowledge_service import KnowledgeService


@pytest.fixture()
def knowledge(tmp_path):
    db = Database(tmp_path / "kb.db")
    db.initialize()
    settings = SettingsManager(tmp_path / "settings.json")
    service = KnowledgeService(
        DocumentRepository(db),
        KnowledgeEntryRepository(db),
        settings,
        persist_dir=tmp_path / "chroma",
    )
    yield service, db
    db.close_all()


@pytest.fixture()
def cv_file(tmp_path):
    path = tmp_path / "cv.txt"
    path.write_text(
        "Amine Benali — Senior Python Developer.\n\n"
        "Eight years of experience building web APIs with FastAPI, Django and PostgreSQL.\n\n"
        "Led a Kubernetes migration that reduced infrastructure costs by 30 percent.\n\n"
        "Fluent in English, French and Arabic. Mentored a team of five engineers.",
        encoding="utf-8",
    )
    return path


def test_txt_parsing(cv_file):
    pages = parse_document(cv_file)
    assert pages and "FastAPI" in pages[0].text


def test_docx_parsing(tmp_path):
    import docx

    document = docx.Document()
    document.add_heading("Experience", level=1)
    document.add_paragraph("Built ML pipelines with Python and scikit-learn.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Skills"
    table.cell(0, 1).text = "Python, SQL"
    path = tmp_path / "cv.docx"
    document.save(path)

    pages = parse_document(path)
    text = pages[0].text
    assert "ML pipelines" in text
    assert "Python, SQL" in text


def test_pdf_parsing(tmp_path):
    import fitz

    path = tmp_path / "cv.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Senior Data Engineer skilled in Spark and Airflow.")
    document.save(path)
    document.close()

    pages = parse_document(path)
    assert pages[0].page == 1
    assert "Spark" in pages[0].text


def test_unsupported_type_rejected(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"not an image")
    with pytest.raises(KnowledgeBaseError):
        parse_document(path)


def test_extractor_maps_sections_to_categories():
    text = (
        "# Education\n"
        "Master of Science in Computer Science, University of Algiers, 2020.\n\n"
        "# Technical Skills\n"
        "Python, FastAPI, PostgreSQL, Docker and Kubernetes.\n\n"
        "# Internships\n"
        "Data engineering intern at Acme, summer 2019.\n\n"
        "# Motivation\n"
        "I want to build reliable products for French-speaking users."
    )
    entries = extract_entries(text, filename="cv.md", default_category="personal_introduction")
    by_category = {entry.category: entry for entry in entries}

    assert by_category["education"].content.startswith("Master of Science")
    assert by_category["technical_skills"].content.startswith("Python")
    assert by_category["internships"].content.startswith("Data engineering")
    assert "reliable products" in by_category["motivation"].content
    assert all(entry.kind == "fact" for entry in entries)


def test_extractor_parses_question_answer_pairs():
    text = (
        "Q: Tell me about yourself.\n"
        "A: Python engineer with eight years of experience.\n\n"
        "Question: Why this company?\n"
        "Answer: Your product and engineering culture match my goals.\n"
    )
    pairs = extract_qa_pairs(text)
    assert [pair[0] for pair in pairs] == [
        "Tell me about yourself.",
        "Why this company?",
    ]

    entries = extract_entries(
        text, filename="hr_questions.txt", default_category="hr_questions"
    )
    assert len(entries) == 2
    assert all(entry.kind == "qa" for entry in entries)
    assert all(entry.category == "hr_questions" for entry in entries)
    assert entries[0].content.startswith("Python engineer")


def test_extractor_parses_french_and_arabic_questions():
    text = (
        "Question : Parlez-moi de vous.\n"
        "Réponse : Ingénieur Python spécialisé dans les API.\n\n"
        "س: ما هي نقاط قوتك؟\n"
        "ج: أحب حل المشكلات المعقدة.\n"
    )
    pairs = extract_qa_pairs(text)
    assert [pair[0] for pair in pairs] == [
        "Parlez-moi de vous.",
        "ما هي نقاط قوتك؟",
    ]
    assert pairs[0][1].startswith("Ingénieur Python")
    assert pairs[1][1].startswith("أحب")


def test_extractor_reads_question_tags():
    entries = extract_entries(
        "Q: How do you design APIs? [tags: FastAPI, Architecture]\n"
        "A: I start contract-first and version the API. [tags: Design]\n",
        filename="questions.txt",
    )
    assert entries[0].tags == ["Design", "FastAPI", "Architecture"]
    assert "tags" not in entries[0].content.casefold()


def test_ingest_and_search(knowledge, cv_file):
    service, _db = knowledge
    document = service.ingest_file(cv_file)
    assert document.status == "indexed"
    assert document.chunks >= 1

    entries = service.list_entries()
    assert len(entries) == 1
    assert entries[0].category == "personal_introduction"
    assert entries[0].source_name == "cv.txt"
    assert "FastAPI" in entries[0].content

    hits = service.search("experience with Python and PostgreSQL", limit=3)
    assert hits
    assert hits[0].filename == "cv.txt"
    assert "FastAPI" in hits[0].text or "Python" in hits[0].text

    entry_hits = service.search_entries("FastAPI PostgreSQL")
    assert entry_hits
    assert entry_hits[0].entry.id == entries[0].id

    docs, chunks = service.stats()
    assert docs == 1
    assert chunks == document.chunks
    assert service.entry_stats() == (1, document.chunks)

    service.remove(document.id)
    assert service.stats() == (0, 0)


def test_search_filters_irrelevant_matches(knowledge, cv_file):
    service, _db = knowledge
    service.ingest_file(cv_file)

    assert service.search("current salary expectations") == []
    assert service.search_entries("current salary expectations") == []
    assert service.search("Python PostgreSQL APIs")


def test_imported_documents_are_unverified_until_confirmed(knowledge, cv_file):
    service, _db = knowledge
    document = service.ingest_file(cv_file)
    assert document.verified is False
    stored = service.list_documents()[0]
    assert stored.verified is False

    assert service.search("FastAPI PostgreSQL")
    assert service.search_verified("FastAPI PostgreSQL") == []

    assert service.set_document_verified(document.id, True) is True
    assert service.list_documents()[0].verified is True
    hits = service.search_verified("FastAPI PostgreSQL")
    assert hits and hits[0].filename == "cv.txt"


def test_search_in_categories_restricts_to_requested_sections(knowledge, cv_file):
    service, _db = knowledge
    document = service.ingest_file(cv_file)
    service.set_document_verified(document.id, True)

    assert service.search_in_categories(
        "FastAPI PostgreSQL", ["professional_projects"]
    ) == []
    hits = service.search_in_categories(
        "FastAPI PostgreSQL", ["personal_introduction"], limit=2
    )
    assert hits and hits[0].category == "personal_introduction"


def test_manual_entries_are_verified_by_default(knowledge):
    service, _db = knowledge
    entry = service.create_entry(
        category="technical_skills",
        title="Primary stack",
        content="Python and FastAPI",
    )
    assert entry.meta == {}
    assert service.is_entry_verified(entry) is True

    service.set_entry_verified(entry.id, False)
    refreshed = service.get_entry(entry.id)
    assert refreshed is not None
    assert service.is_entry_verified(refreshed) is False


def test_ingest_categorised_markdown(tmp_path, knowledge):
    service, _db = knowledge
    path = tmp_path / "profile.md"
    path.write_text(
        "# Education\nMaster's degree in Software Engineering.\n\n"
        "# Professional Experience\nBuilt payment APIs serving 2M requests per day.\n\n"
        "# Technical Skills\nPython, FastAPI, PostgreSQL, Docker.\n",
        encoding="utf-8",
    )
    document = service.ingest_file(path)
    assert document.status == "indexed"

    categories = {entry.category for entry in service.list_entries()}
    assert {"education", "professional_projects", "technical_skills"} <= categories
    assert service.search_entries("payment APIs", category="professional_projects")


def test_duplicate_file_is_skipped(knowledge, cv_file):
    service, _db = knowledge
    first = service.ingest_file(cv_file)
    second = service.ingest_file(cv_file)
    assert first.id == second.id
    assert service.stats()[0] == 1


def test_manual_qa_crud_and_exact_duplicate(knowledge):
    service, _db = knowledge
    entry = service.create_entry(
        category="hr_questions",
        title="Tell me about yourself.",
        content="Python engineer with eight years of experience.",
        tags=["intro", "Python"],
    )
    assert entry.kind == "qa"
    assert entry.question_key == "tell me about yourself"
    assert entry.chunks >= 1
    assert service.entry_stats() == (1, entry.chunks)

    with pytest.raises(DuplicateQuestionError) as excinfo:
        service.create_entry(
            category="technical_questions",
            title="  Tell me about yourself!  ",
            content="Another answer.",
        )
    assert excinfo.value.existing_title == "Tell me about yourself."

    duplicate = service.create_entry(
        category="hr_questions",
        title="Tell me about yourself!",
        content="A deliberately separate answer.",
        allow_duplicate=True,
    )
    assert duplicate.id != entry.id
    assert service.entry_stats()[0] == 2

    updated = service.update_entry(
        entry.id,
        category="technical_questions",
        title="How do you keep APIs reliable?",
        content="Contract tests, observability and graceful degradation.",
        tags="API, Reliability",
    )
    assert updated.category == "technical_questions"
    assert updated.kind == "qa"
    assert updated.question_key == "how do you keep apis reliable"
    assert updated.tags == ["API", "Reliability"]
    assert service.search_entries("observability API")

    assert service.delete_entry(updated.id) is True
    assert service.delete_entry(updated.id) is False


def test_semantic_duplicate_detection(knowledge):
    service, _db = knowledge
    service.create_entry(
        category="hr_questions",
        title="Tell me about yourself.",
        content="Python engineer with eight years of experience.",
    )

    with pytest.raises(DuplicateQuestionError):
        service.create_entry(
            category="hr_questions",
            title="Can you tell me about yourself?",
            content="Another answer.",
        )


def test_semantically_similar_questions_can_remain_distinct(knowledge):
    service, _db = knowledge
    service.create_entry(
        category="hr_questions",
        title="Tell me about a time you handled conflict.",
        content="I mediated a disagreement between two teams and agreed on a shared plan.",
    )

    second = service.create_entry(
        category="hr_questions",
        title="Tell me about a time you led a project.",
        content="I led a four-person team through a zero-downtime migration.",
    )
    assert second.question_key == "tell me about a time you led a project"
    assert service.entry_stats()[0] == 2


def test_entry_validation(knowledge):
    service, _db = knowledge
    with pytest.raises(ValidationError):
        service.create_entry(category="unknown", title="Title", content="Body")
    with pytest.raises(ValidationError):
        service.create_entry(category="education", title="  ", content="Body")
    with pytest.raises(ValidationError):
        service.create_entry(category="education", title="Title", content="")


def test_url_import_and_duplicate_skip(knowledge):
    service, _db = knowledge
    content = UrlContent(
        url="https://portfolio.example.com",
        kind="portfolio_url",
        title="Amine — Portfolio",
        text=(
            "Professional Experience\n"
            "Built a FastAPI platform for recruiting teams.\n\n"
            "Technical Skills\n"
            "Python, PostgreSQL, Docker and AWS."
        ),
    )
    calls: list[str] = []

    def fetcher(url: str) -> UrlContent:
        calls.append(url)
        return content

    entries = service.import_url("https://portfolio.example.com", fetcher=fetcher)
    assert len(entries) == 2
    assert all(entry.source_url == content.url for entry in entries)
    assert all(entry.source_type == "portfolio_url" for entry in entries)
    assert {entry.category for entry in entries} == {
        "professional_projects",
        "technical_skills",
    }
    assert service.stats()[0] == 1

    again = service.import_url("https://portfolio.example.com", fetcher=fetcher)
    assert {entry.id for entry in again} == {entry.id for entry in entries}
    assert calls == [content.url]


def test_url_import_rejects_empty_page(knowledge):
    service, _db = knowledge

    def fetcher(url: str) -> UrlContent:
        return UrlContent(url=url, kind="portfolio_url", title="Empty", text=" ")

    with pytest.raises(KnowledgeBaseError):
        service.import_url("https://example.com", fetcher=fetcher)


def test_detect_url_kind():
    assert detect_url_kind("https://github.com/octocat") == "github_profile"
    assert detect_url_kind("https://github.com/octocat/Hello-World") == "github_repo"
    assert detect_url_kind("https://github.com/topics/python") == "portfolio_url"
    assert detect_url_kind("https://example.com/about") == "portfolio_url"


def test_normalize_url_accepts_bare_domains():
    assert (
        normalize_url("imen-bouchriha.netlify.app")
        == "https://imen-bouchriha.netlify.app"
    )
    assert normalize_url("github.com/octocat") == "https://github.com/octocat"
    assert (
        normalize_url("  https://example.com/path  ")
        == "https://example.com/path"
    )
    assert normalize_url("ftp://example.com") == "ftp://example.com"
    assert normalize_url("not a url") == "not a url"


def test_url_import_adds_https_to_a_bare_domain(knowledge):
    service, _db = knowledge
    calls: list[str] = []

    def fetcher(url: str) -> UrlContent:
        calls.append(url)
        return UrlContent(
            url=url,
            kind="portfolio_url",
            title="Portfolio",
            text="Professional Experience\nBuilt banking APIs with FastAPI and PostgreSQL.",
        )

    entries = service.import_url("imen-bouchriha.netlify.app", fetcher=fetcher)
    assert calls == ["https://imen-bouchriha.netlify.app"]
    assert entries
    assert all(
        entry.source_url == "https://imen-bouchriha.netlify.app"
        for entry in entries
    )


def test_fetch_html_page_strips_scripts():
    html = (
        "<html><head><title>My Portfolio</title><style>.x{color:red}</style></head>"
        "<body><h1>Amine Benali</h1><p>I build FastAPI platforms for recruiting teams.</p>"
        "<p>I also maintain open-source developer tools.</p>"
        "<script>ignore_me()</script><noscript>hidden</noscript></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        content = fetch_url("https://portfolio.example.com", client=client)

    assert content.kind == "portfolio_url"
    assert content.title == "My Portfolio"
    assert "FastAPI" in content.text
    assert "ignore_me" not in content.text
    assert "hidden" not in content.text


def test_fetch_spa_page_uses_public_meta_description():
    html = (
        "<html><head><title>My Portfolio</title>"
        '<meta name="description" content="Full-stack engineer building '
        'multi-tenant SaaS and AI automation.">'
        "</head><body><div id='root'></div>"
        "<script>ignore_me()</script></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://portfolio.example.com"
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        content = fetch_url("portfolio.example.com", client=client)

    assert content.kind == "portfolio_url"
    assert content.title == "My Portfolio"
    assert "multi-tenant SaaS" in content.text
    assert "ignore_me" not in content.text


def test_fetch_github_repository():
    readme = base64.b64encode(b"# Demo\nA FastAPI service with tests.").decode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/octocat/demo":
            payload = {
                "full_name": "octocat/demo",
                "description": "Demo repository",
                "language": "Python",
                "topics": ["fastapi", "api"],
                "stargazers_count": 42,
                "forks_count": 7,
                "open_issues_count": 1,
                "homepage": "https://demo.example.com",
            }
            return httpx.Response(200, json=payload)
        if request.url.path == "/repos/octocat/demo/readme":
            return httpx.Response(200, json={"content": readme})
        return httpx.Response(404, json={"message": "Not Found"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        content = fetch_url("https://github.com/octocat/demo", client=client)

    assert content.kind == "github_repo"
    assert content.title == "octocat/demo"
    assert "Python" in content.text
    assert "42" in content.text
    assert "FastAPI service" in content.text


def test_fetch_github_profile():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/users/octocat":
            return httpx.Response(
                200,
                json={
                    "login": "octocat",
                    "name": "The Octocat",
                    "bio": "Builds developer tools",
                    "company": "GitHub",
                    "location": "San Francisco",
                    "blog": "https://example.com",
                    "public_repos": 8,
                    "followers": 100,
                },
            )
        if request.url.path == "/users/octocat/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "name": "demo",
                        "description": "A demo repository",
                        "language": "Python",
                        "stargazers_count": 12,
                    }
                ],
            )
        return httpx.Response(404, json={"message": "Not Found"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        content = fetch_url("https://github.com/octocat", client=client)

    assert content.kind == "github_profile"
    assert content.title == "The Octocat"
    assert "Builds developer tools" in content.text
    assert "demo" in content.text
