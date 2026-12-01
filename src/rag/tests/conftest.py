# Shared setup for the rag tests: a temporary data folder, small made-up PDFs, and an offline stand-in for Chroma's
# embedding model (the real one is an ~80 MB download), so every test runs offline in a few seconds.
import hashlib
import json
import os

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")  # keep Chroma from contacting its telemetry service

import chromadb  # noqa: E402
import numpy as np  # noqa: E402
import pymupdf  # noqa: E402
import pytest  # noqa: E402
from chromadb.api.types import EmbeddingFunction  # noqa: E402
from chromadb.utils.embedding_functions import register_embedding_function  # noqa: E402

import beyond_eta_rag  # noqa: E402
from beyond_eta_rag import download, ingest, query, serve  # noqa: E402


@register_embedding_function
class WordHashEmbedding(EmbeddingFunction):
    """Each word is hashed into one of 256 slots, so passages sharing words with the question come out closest."""

    def __init__(self):
        pass

    def __call__(self, input):
        vectors = []
        for text in input:
            v = np.zeros(256, dtype=np.float32)
            for word in text.lower().split():
                v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 256] += 1
            norm = np.linalg.norm(v)
            vectors.append(v / norm if norm else v)
        return vectors

    @staticmethod
    def name():
        return "word-hash-test"

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return WordHashEmbedding()


class OfflineClient:
    """The real Chroma database on disk, with every collection using the stand-in embedding."""

    def __init__(self, real, path):
        self.client = real(path=path)

    def get_or_create_collection(self, name):
        return self.client.get_or_create_collection(name, embedding_function=WordHashEmbedding())

    def get_collection(self, name):
        return self.client.get_collection(name, embedding_function=WordHashEmbedding())

    def list_collections(self):
        return self.client.list_collections()


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """An empty data folder used by every rag step in place of src/rag/data."""
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path))  # for steps run as separate processes
    for module in (beyond_eta_rag, ingest, query, serve):
        monkeypatch.setattr(module, "DATA", tmp_path)
    monkeypatch.setattr(download, "DEFAULT_OUTPUT", tmp_path / "raw")
    real = chromadb.PersistentClient
    monkeypatch.setattr(chromadb, "PersistentClient", lambda path: OfflineClient(real, path))
    return tmp_path


def write_pdf(path, pages):
    """A PDF with one page per string."""
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        assert page.insert_textbox(page.rect + (36, 36, -36, -36), text, fontsize=6) >= 0, "text does not fit"
    document.save(path)


@pytest.fixture
def add_report(data_dir):
    """Writes a report PDF into raw/ and records it in manifest.json, as download.py does."""
    raw = data_dir / "raw"
    raw.mkdir(exist_ok=True)
    manifest_path = raw / "manifest.json"

    def add(name, pages, year=2025, label="Week of May 12"):
        filename = f"{year}-{name}.pdf"
        write_pdf(raw / filename, pages)
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"reports": {}}
        url = f"https://www.cambridgema.gov/files/{filename}"
        manifest["reports"][url] = {
            "year": year, "label": label, "url": url, "filename": filename,
            "sha256": hashlib.sha256((raw / filename).read_bytes()).hexdigest(),
        }
        manifest_path.write_text(json.dumps(manifest))
        return filename

    return add


def words(n, prefix="w"):
    return " ".join(f"{prefix}{i}" for i in range(n))
