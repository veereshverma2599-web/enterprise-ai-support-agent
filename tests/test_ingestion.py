import pytest

from app.core.exceptions import InvalidInputError
from app.ingestion.chunker import chunk_document
from app.ingestion.loaders import LoadedDocument, Page, load_document
from app.ingestion.metadata import extract_metadata
from tests.conftest import ALICE, ERIN


def test_markdown_chunks_follow_headings():
    text = "# Guide\n\nIntro.\n\n## Setup\n\n### Windows\n\nStep one.\n\n## Usage\n\nRun it.\n"
    chunks = chunk_document(load_document("guide.md", text.encode()), 500, 50)
    assert [(c.section, c.text) for c in chunks] == [
        ("", "Intro."),
        ("Setup > Windows", "Step one."),
        ("Usage", "Run it."),
    ]


def test_long_section_is_split_within_the_limit():
    text = "## Long\n\n" + "This is one sentence of the text. " * 60
    chunks = chunk_document(load_document("long.md", text.encode()), 300, 40)
    assert len(chunks) > 5
    assert all(len(c.text) <= 300 and c.section == "Long" for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_heading_inside_a_code_block_is_not_a_section():
    text = "## Real\n\n```\n# comment\n```\n"
    chunks = chunk_document(load_document("a.md", text.encode()), 500, 50)
    assert [c.section for c in chunks] == ["Real"]


def test_numbered_list_in_a_text_file_is_not_a_heading():
    document = LoadedDocument(
        "a.txt", ".txt", [Page("1. Restart\n\nBody text.\n1. Open the menu\n2. Click save")], {}
    )
    chunks = chunk_document(document, 500, 50)
    assert [c.section for c in chunks] == ["1. Restart"]
    assert "2. Click save" in chunks[0].text


def test_front_matter_becomes_metadata():
    raw = b"---\ntitle: My Title\ncategory: HR\naccess: staff\nowner: People\n---\nBody of text."
    document, meta = extract_metadata(load_document("x.txt", raw))
    assert (meta.title, meta.category, meta.access) == ("My Title", "hr", "staff")
    assert meta.extra == {"owner": "People"}
    assert document.pages[0].text == "Body of text."


def test_category_is_inferred_and_access_can_be_overridden():
    raw = b"# VPN notes\n\nThe VPN gateway and the network router use DNS. The VPN is stable."
    _, meta = extract_metadata(load_document("vpn.md", raw), access_override="staff")
    assert (meta.title, meta.category, meta.access) == ("VPN notes", "network", "staff")


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("tool.exe", b"MZ"),
        ("empty.txt", b"   \n"),
        ("latin.txt", "é".encode("latin-1")),
        ("fake.pdf", b"this is not a pdf"),
        ("", b"text"),
    ],
)
def test_bad_files_are_rejected(name, content):
    with pytest.raises(InvalidInputError):
        load_document(name, content)


def test_directory_parts_are_removed_from_file_names():
    assert load_document("..\\..\\etc/notes.txt", b"hello").filename == "notes.txt"


def test_pdf_chunks_keep_page_and_section(container):
    hits = container.retriever.search("mileage private car reimbursed", access=["all"], top_k=1)
    chunk = hits[0].chunk
    assert chunk.filename == "travel_and_expense_policy.pdf"
    assert (chunk.page, chunk.section) == (2, "5. Mileage")


def test_reingestion_is_idempotent_and_replaces_old_chunks(container):
    before = container.store.count()
    first, status = container.ingestion.ingest("note.txt", b"The zebra code is 1234.")
    assert status == "indexed"
    assert container.ingestion.ingest("note.txt", b"The zebra code is 1234.")[1] == "unchanged"

    second, status = container.ingestion.ingest("note.txt", b"The zebra code is 9999.")
    assert (status, second.id) == ("indexed", first.id)
    assert container.store.count() == before + 1
    hits = container.retriever.search("zebra code", access=["all"])
    assert hits[0].chunk.text == "The zebra code is 9999."
    assert all("1234" not in c.text for c in container.store.all_chunks())

    container.ingestion.delete(first.id)
    assert container.store.count() == before
    assert container.retriever.search("zebra", access=["all"]) == []


def test_bootstrap_twice_changes_nothing(container):
    chunks, tickets = container.store.count(), len(container.tickets.search(ERIN, limit=100))
    container.bootstrap()
    assert container.store.count() == chunks
    assert len(container.tickets.search(ERIN, limit=100)) == tickets


def test_staff_documents_are_hidden_from_employees(container):
    assert "service_desk_runbook.md" in {d.filename for d in container.ingestion.list(ERIN)}
    assert "service_desk_runbook.md" not in {d.filename for d in container.ingestion.list(ALICE)}
