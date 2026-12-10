from knowledge_base.chunker import chunk_text, normalize_text


def test_short_text_single_chunk():
    assert chunk_text("Hello world.", size=500) == ["Hello world."]


def test_empty_text():
    assert chunk_text("   \n\n ") == []


def test_chunks_respect_size():
    text = " ".join(f"Sentence number {i} talks about Python and data." for i in range(80))
    chunks = chunk_text(text, size=300, overlap=40)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 300


def test_content_is_preserved():
    text = (
        "First paragraph about FastAPI and PostgreSQL.\n\n"
        "Second paragraph about Kubernetes migration.\n\n"
        "Third paragraph about team leadership."
    )
    chunks = chunk_text(text, size=90, overlap=20)
    joined = " ".join(chunks)
    for token in ("FastAPI", "PostgreSQL", "Kubernetes", "leadership"):
        assert token in joined


def test_normalize_collapses_whitespace():
    assert normalize_text("a   b\n\n\n\nc") == "a b\n\nc"
