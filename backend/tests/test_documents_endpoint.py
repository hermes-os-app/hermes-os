"""§13 — /documents/index, the REST face of document ingestion.

Focus is on the boundary this route owns: distinguishing *why* an
ingestion failed. "Aegis said no", "wrong format forever", "library not
installed" and "file has no text" all deserve different reactions from a
caller, so they must not collapse into one generic error.
"""
from __future__ import annotations

from pathlib import Path


from backend.documents.extractor import (
    MissingExtractorDependencyError,
    UnsupportedDocumentError,
)


def test_index_a_real_text_file(client, tmp_path, monkeypatch):
    """Le fichier est réel, l'extraction aussi ; seul le vecteur est doublé.

    Ce test était le seul du fichier à atteindre le vrai `_echo`, donc la
    vraie `OllamaEmbeddingFunction`, qui ouvre son propre `httpx.Client`
    vers `/api/embeddings` — hors de portée du client factice que le
    fixture injecte. Il ne ralentissait pas : il pendait, et la suite
    entière avec lui (HOS-112).

    Ce qu'il vérifie est intact — la route extrait le texte, reconnaît le
    format, compte les caractères et rapporte des morceaux. Le stockage du
    vecteur lui-même relève de `test_semantic.py`, qui le couvre avec une
    fonction d'embedding factice ; le docstring de `conftest.py` désigne
    déjà cette répartition.
    """
    source = tmp_path / "notes.md"
    source.write_text("# Titre\n\nDu contenu indexable.", encoding="utf-8")

    monkeypatch.setattr(
        "backend.api.routes.documents.file_tools.read_bytes",
        lambda aegis, path, project_id=None: source.read_bytes(),
    )

    class EchoSansVecteur:
        def index_document(self, doc_id, text, metadata, project_id=None):
            assert text.strip(), "la route doit livrer le texte extrait"
            return 1

    monkeypatch.setattr("backend.api.routes.documents._echo", lambda: EchoSansVecteur())

    response = client.post("/documents/index", json={"path": str(source)})

    assert response.status_code == 200
    body = response.json()
    assert body["indexed"] is True
    assert body["chunks"] >= 1
    assert body["format"] == "md"
    assert body["characters"] > 0


def test_metadata_records_where_the_text_came_from(client, tmp_path, monkeypatch):
    """Without source_path a retrieved chunk can't be traced back to its
    file, which makes citation (§13) impossible."""
    source = tmp_path / "spec.md"
    source.write_text("contenu", encoding="utf-8")
    captured = {}

    monkeypatch.setattr(
        "backend.api.routes.documents.file_tools.read_bytes",
        lambda aegis, path, project_id=None: source.read_bytes(),
    )

    class FakeEcho:
        def index_document(self, doc_id, text, metadata, project_id=None):
            captured["doc_id"] = doc_id
            captured["metadata"] = metadata
            return 1

    monkeypatch.setattr("backend.api.routes.documents._echo", lambda: FakeEcho())

    client.post("/documents/index", json={"path": str(source)})

    assert captured["doc_id"] == "spec.md"  # defaults to the filename
    assert captured["metadata"]["source_path"] == str(source)
    assert captured["metadata"]["format"] == "md"


def test_aegis_refusal_is_403_not_500(client, tmp_path, monkeypatch):
    def refuse(aegis, path, project_id=None):
        raise PermissionError("path outside ALLOWED_PATHS")

    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes", refuse)

    response = client.post("/documents/index", json={"path": "/etc/passwd"})

    assert response.status_code == 403
    assert "ALLOWED_PATHS" in response.json()["detail"]


def test_missing_file_is_404(client, monkeypatch):
    def missing(aegis, path, project_id=None):
        raise FileNotFoundError("No such file: /tmp/absent.md")

    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes", missing)

    assert client.post("/documents/index", json={"path": "/tmp/absent.md"}).status_code == 404


def test_unsupported_format_is_415(client, monkeypatch):
    monkeypatch.setattr(
        "backend.api.routes.documents.file_tools.read_bytes",
        lambda aegis, path, project_id=None: b"\x89PNG",
    )

    response = client.post("/documents/index", json={"path": "/x/capture.png"})

    assert response.status_code == 415
    assert "analyze_image" in response.json()["detail"]


def test_missing_library_is_501_not_415(client, monkeypatch):
    """Distinct from 415 on purpose: 501 is fixable with a pip install,
    415 never will be. Collapsing them sends the user down the wrong path."""
    monkeypatch.setattr(
        "backend.api.routes.documents.file_tools.read_bytes",
        lambda aegis, path, project_id=None: b"%PDF-1.4",
    )

    def no_library(path, data=None):
        raise MissingExtractorDependencyError("PDF extraction needs 'pypdf'")

    monkeypatch.setattr("backend.api.routes.documents.extract_text", no_library)

    response = client.post("/documents/index", json={"path": "/x/doc.pdf"})

    assert response.status_code == 501
    assert "pypdf" in response.json()["detail"]


def test_empty_extraction_reports_why_instead_of_indexing_nothing(
    client, tmp_path, monkeypatch
):
    """A scanned PDF yields no text. Indexing it silently would create a
    document that can never match a query, with no trace of the reason."""
    monkeypatch.setattr(
        "backend.api.routes.documents.file_tools.read_bytes",
        lambda aegis, path, project_id=None: b"%PDF-1.4",
    )

    from backend.documents.extractor import ExtractedDocument

    monkeypatch.setattr(
        "backend.api.routes.documents.extract_text",
        lambda path, data=None: ExtractedDocument(
            text="   ", format="pdf", units=3, warnings=("no text layer found",)
        ),
    )

    body = client.post("/documents/index", json={"path": "/x/scan.pdf"}).json()

    assert body["indexed"] is False
    assert body["chunks"] == 0
    assert body["reason"] == "no extractable text"
    assert any("no text layer" in w for w in body["warnings"])


def test_unsupported_and_missing_dependency_are_different_types():
    assert not issubclass(MissingExtractorDependencyError, UnsupportedDocumentError)
    assert not issubclass(UnsupportedDocumentError, MissingExtractorDependencyError)


# 2026-09-28 : « Question aux documents » était vide — aucun moyen de rien
# indexer depuis le cockpit sauf un fichier à la fois. Un dossier passe par
# la même porte, fichier par fichier, et `.env` (format texte accepté) ne
# doit jamais être lu au passage.
def _dossier(tmp_path):
    racine = tmp_path / "notes"
    (racine / "sous").mkdir(parents=True)
    (racine / "a.md").write_text("# A\n\nPremier document.", encoding="utf-8")
    (racine / "sous" / "b.txt").write_text("Second document.", encoding="utf-8")
    (racine / ".env").write_text("OPENROUTER_API_KEY=secret", encoding="utf-8")
    (racine / ".git").mkdir()
    (racine / ".git" / "config").write_text("[core]", encoding="utf-8")
    (racine / "node_modules" / "x").mkdir(parents=True)
    (racine / "node_modules" / "x" / "index.js").write_text("module.exports=1", encoding="utf-8")
    (racine / "image.png").write_bytes(b"\x89PNG")
    return racine


class _EchoSynchro:
    """L'état de synchronisation réel (Lot B, item 9), dans un fichier jetable."""

    def __init__(self) -> None:
        import tempfile

        from backend.memory.synchro import EtatSynchro

        self.synchro = EtatSynchro(Path(tempfile.mkdtemp()) / "connaissance.db")
        self.retires: list[str] = []

    def supprimer_document(self, prefixe: str) -> int:
        self.retires.append(prefixe)
        return 1


def test_a_folder_is_indexed_file_by_file_without_hidden_files(client, tmp_path, monkeypatch):
    racine = _dossier(tmp_path)
    lus: list[str] = []
    indexes: list[tuple[str, dict]] = []

    monkeypatch.setattr("backend.api.routes.documents.file_tools.list_directory",
                        lambda aegis, path, project_id=None: [])

    def lire(aegis, path, project_id=None):
        lus.append(path)
        from pathlib import Path
        return Path(path).read_bytes()

    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes", lire)

    class Echo(_EchoSynchro):
        def index_document(self, doc_id, text, metadata, project_id=None):
            indexes.append((doc_id, metadata))
            return 1

    monkeypatch.setattr("backend.api.routes.documents._echo", lambda: Echo())

    body = client.post("/documents/index", json={"path": str(racine)}).json()

    assert body["indexed"] is True and body["format"] == "dossier"
    assert body["units"] == 2 and body["chunks"] == 2
    assert sorted(d for d, _ in indexes) == ["notes/a.md", "notes/sous/b.txt"]
    assert {m["source"] for _, m in indexes} == {"notes/a.md", "notes/sous/b.txt"}
    assert not any(".env" in p or ".git" in p or "node_modules" in p for p in lus), lus


def test_reindexing_a_folder_embeds_only_what_changed(client, tmp_path, monkeypatch):
    """§9.3 Lot B, item 9 : un dossier se ré-embarquait en entier — ~20 s
    de CPU par page — pour un seul fichier modifié ; un fichier supprimé
    restait dans l'index."""
    racine = _dossier(tmp_path)
    monkeypatch.setattr("backend.api.routes.documents.file_tools.list_directory",
                        lambda aegis, path, project_id=None: [])
    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes",
                        lambda aegis, path, project_id=None: Path(path).read_bytes())
    indexes: list[str] = []

    class Echo(_EchoSynchro):
        def index_document(self, doc_id, text, metadata, project_id=None):
            indexes.append(doc_id)
            return 1

    echo = Echo()
    monkeypatch.setattr("backend.api.routes.documents._echo", lambda: echo)
    client.post("/documents/index", json={"path": str(racine)})
    indexes.clear()
    (racine / "a.md").write_text("# A\n\nréécrit", encoding="utf-8")
    (racine / "sous" / "b.txt").unlink()
    body = client.post("/documents/index", json={"path": str(racine)}).json()
    assert indexes == ["notes/a.md"]
    assert echo.retires == ["notes/sous/b.txt"]
    assert (body["units"], body["unchanged"], body["removed"]) == (1, 0, 1)


def test_a_folder_refused_by_aegis_is_a_403_and_nothing_is_read(client, tmp_path, monkeypatch):
    racine = _dossier(tmp_path)

    def refuser(aegis, path, project_id=None):
        raise PermissionError("hors ALLOWED_PATHS")

    def lire(*a, **k):
        raise AssertionError("aucun fichier ne doit être lu")

    monkeypatch.setattr("backend.api.routes.documents.file_tools.list_directory", refuser)
    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes", lire)

    assert client.post("/documents/index", json={"path": str(racine)}).status_code == 403


def test_a_file_refused_inside_a_folder_is_reported_not_swallowed(client, tmp_path, monkeypatch):
    racine = _dossier(tmp_path)
    monkeypatch.setattr("backend.api.routes.documents.file_tools.list_directory",
                        lambda aegis, path, project_id=None: [])

    def lire(aegis, path, project_id=None):
        if path.endswith("b.txt"):
            raise PermissionError("lien vers l'extérieur")
        from pathlib import Path
        return Path(path).read_bytes()

    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes", lire)

    class Echo(_EchoSynchro):
        def index_document(self, doc_id, text, metadata, project_id=None):
            return 1

    monkeypatch.setattr("backend.api.routes.documents._echo", lambda: Echo())

    body = client.post("/documents/index", json={"path": str(racine)}).json()
    assert body["units"] == 1
    assert any("sous/b.txt" in w and "extérieur" in w for w in body["warnings"])


def test_an_embedding_outage_mid_folder_keeps_the_count_not_a_500(client, tmp_path, monkeypatch):
    """Mesuré le 2026-09-28 : le service d'embedding a dépassé son délai au
    milieu d'un dossier, et la route a rendu un 500 — ce qui était déjà
    indexé n'était plus dit nulle part."""
    from backend.embeddings.client import EmbeddingServiceError

    racine = _dossier(tmp_path)
    monkeypatch.setattr("backend.api.routes.documents.file_tools.list_directory",
                        lambda aegis, path, project_id=None: [])
    monkeypatch.setattr("backend.api.routes.documents.file_tools.read_bytes",
                        lambda aegis, path, project_id=None: __import__("pathlib").Path(path).read_bytes())

    class Echo(_EchoSynchro):
        appels = 0

        def index_document(self, doc_id, text, metadata, project_id=None):
            Echo.appels += 1
            if Echo.appels == 2:
                raise EmbeddingServiceError("hermes-os-embedding injoignable : timed out")
            return 3

    monkeypatch.setattr("backend.api.routes.documents._echo", lambda: Echo())

    response = client.post("/documents/index", json={"path": str(racine)})
    assert response.status_code == 200
    body = response.json()
    assert body["units"] == 1 and body["chunks"] == 3
    assert any("arrêtée" in w for w in body["warnings"])
