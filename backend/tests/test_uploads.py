"""POST /documents: the name and the place of an uploaded file, and what a refused or failed upload leaves behind.

The endpoint function is called directly, on in-memory tables and a temporary upload folder. SQLite is
synchronous, so the session methods that the endpoint awaits are wrapped."""
import asyncio
import errno
import importlib
import io
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from database import Base
from models import AuditLog, Document
from routers import documents

MANAGER = SimpleNamespace(id=1, role="DocumentManager")
MB = 1024 * 1024


@pytest.fixture
def db():
    """Empty tables."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        async def commit():
            session.commit()

        async def refresh(instance):
            session.refresh(instance)

        yield SimpleNamespace(add=session.add, commit=commit, refresh=refresh, session=session)
    engine.dispose()


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The upload folder. It does not exist yet, as on a new installation."""
    monkeypatch.setattr(documents, "UPLOAD_DIR", str(tmp_path / "uploads"))
    return tmp_path / "uploads"


@pytest.fixture
def ocr_calls(monkeypatch):
    """The calls of process_ocr, which does nothing else here."""
    calls = []

    async def record(*args):
        calls.append(args)

    monkeypatch.setattr(documents, "process_ocr", record)
    return calls


@pytest.fixture
def upload(db, folder, ocr_calls):
    """Send a file, run the background tasks as the server does, and return the document."""
    async def request(filename, file, user):
        tasks = BackgroundTasks()
        document = await documents.upload_document("Contract", UploadFile(file, filename=filename), tasks, user, db)
        await tasks()
        return document

    return lambda filename, content=b"content", user=MANAGER: asyncio.run(request(filename, io.BytesIO(content), user))


def leftovers(db, folder):
    """Files, documents and audit entries. Rows that were added but not committed count as well."""
    db.session.flush()
    files = list(folder.iterdir()) if folder.exists() else []
    return files + db.session.scalars(select(Document)).all() + db.session.scalars(select(AuditLog)).all()


# --- names and paths ---

@pytest.mark.parametrize("sent, stored", [
    pytest.param("contract.pdf", "contract.pdf", id="plain"),
    pytest.param("2026/contract.pdf", "contract.pdf", id="slash"),
    pytest.param("C:\\Users\\budi\\contract.pdf", "contract.pdf", id="backslash"),
    pytest.param("a/b\\contract.pdf", "contract.pdf", id="backslash after a slash"),
    pytest.param("a\\b/contract.pdf", "contract.pdf", id="slash after a backslash"),
    pytest.param("../x.pdf", "x.pdf", id="parent folder"),
    pytest.param("x/../../main.py", "main.py", id="out of the upload folder"),  # On Windows, this replaced backend/main.py
    pytest.param("con\x00tra\r\nct\x7f\x9f.pdf", "contract.pdf", id="control characters"),
    pytest.param(" \x00 contract.pdf\t", "contract.pdf", id="surrounding whitespace"),
    pytest.param(None, "file", id="no name"),
    pytest.param("", "file", id="empty"),
    pytest.param(" \x00", "file", id="nothing visible"),
    pytest.param("2026/", "file", id="only a folder"),
    pytest.param("..", "file", id="only dots"),
    pytest.param("Akta Ñandú 契約書 📄.pdf", "Akta Ñandú 契約書 📄.pdf", id="unicode"),
    pytest.param("a" * 146 + ".pdf", "a" * 146 + ".pdf", id="150 characters"),
    pytest.param("a" * 147 + ".PDF", "a" * 146 + ".PDF", id="151 characters"),
    pytest.param("a" * 151, "a" * 150, id="too long, no extension"),
    pytest.param("a." + "b" * 200, "a." + "b" * 148, id="too long, and the suffix is not an extension"),
])
def test_name_is_cleaned_and_the_file_is_stored_in_the_upload_folder(upload, folder, sent, stored):
    document = upload(sent, b"content")
    assert document.filename == stored
    [file] = folder.iterdir()
    assert file == Path(document.file_path)
    assert file.read_bytes() == b"content"


@pytest.mark.parametrize("name, extension", [
    ("contract.pdf", ".pdf"),
    ("SCAN.PDF", ".pdf"),
    ("backup.tar.gz", ".gz"),
    ("notes", ""),
    ("notes.", ""),
    ("v1.2 final", ""),
    ("kontrak.é", ""),
    ("a.0123456789", ".0123456789"),
    ("a.0123456789a", ""),
])
def test_stored_path_has_nothing_of_the_name_but_a_clean_extension(upload, name, extension):
    path = Path(upload(name).file_path)
    assert re.fullmatch("[0-9a-f]{32}", path.stem)
    assert path.suffix == extension


def test_uploads_with_the_same_name_do_not_share_a_file(upload):
    first, second = upload("invoice.pdf", b"first"), upload("invoice.pdf", b"second")
    assert first.id != second.id
    assert Path(first.file_path).read_bytes() == b"first"
    assert Path(second.file_path).read_bytes() == b"second"


def test_ocr_reads_the_stored_file(upload, ocr_calls):
    document = upload("contract.pdf")
    assert ocr_calls == [(document.id, document.file_path)]


def test_audit_entry_has_the_cleaned_name(db, upload):
    upload("2026/contract\n.pdf")
    entries = db.session.execute(select(AuditLog.user_id, AuditLog.action, AuditLog.details)).all()
    assert entries == [(MANAGER.id, "UPLOAD", "Uploaded document: contract.pdf")]


# --- size ---

def test_backend_does_not_start_with_a_bad_limit(monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "0")
    monkeypatch.delitem(sys.modules, "routers.documents")
    with pytest.raises(RuntimeError, match="MAX_UPLOAD_MB"):
        importlib.import_module("routers.documents")


def test_upload_of_exactly_the_limit_is_stored_completely(upload, monkeypatch):
    monkeypatch.setattr(documents, "MAX_UPLOAD_MB", 2)
    content = os.urandom(2 * MB)
    document = upload("scan.pdf", content)
    assert Path(document.file_path).read_bytes() == content
    assert document.file_size == len(content)


@pytest.mark.parametrize("size, answer", [
    pytest.param(2 * MB + 1, (413, "File is too large (limit 2 MB)"), id="too large"),
    pytest.param(0, (400, "File is empty"), id="empty"),
])
def test_refused_upload_leaves_nothing_behind(db, folder, upload, monkeypatch, size, answer):
    monkeypatch.setattr(documents, "MAX_UPLOAD_MB", 2)
    with pytest.raises(HTTPException) as refused:
        upload("scan.pdf", bytes(size))
    assert (refused.value.status_code, refused.value.detail) == answer
    assert leftovers(db, folder) == []


def test_too_large_upload_is_written_in_chunks_and_only_up_to_the_limit(upload, monkeypatch):
    written = []

    class Recorder(io.FileIO):
        def write(self, data):
            written.append(len(data))
            return super().write(data)

    monkeypatch.setattr(documents, "open", Recorder, raising=False)  # Hides the builtin in this module
    monkeypatch.setattr(documents, "MAX_UPLOAD_MB", 2)
    with pytest.raises(HTTPException):
        upload("scan.pdf", bytes(5 * MB))
    assert written == [MB, MB]


@pytest.mark.parametrize("role", ["Reviewer", "Viewer"])
def test_role_is_checked_before_the_file(db, folder, upload, role):
    with pytest.raises(HTTPException) as refused:
        upload("scan.pdf", b"", SimpleNamespace(id=1, role=role))  # Empty, but the answer is not 400
    assert refused.value.status_code == 403
    assert not folder.exists()
    assert leftovers(db, folder) == []


# --- errors ---

@pytest.mark.parametrize("error", [ConnectionError, asyncio.CancelledError])
def test_failed_commit_removes_the_file(db, folder, upload, error):
    async def commit():
        assert len(list(folder.iterdir())) == 1
        raise error

    db.commit = commit
    with pytest.raises(error):
        upload("contract.pdf")
    assert list(folder.iterdir()) == []


def test_full_disk_leaves_no_partial_file(db, folder, upload, monkeypatch):
    class FullDisk(io.FileIO):
        def write(self, data):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(documents, "open", FullDisk, raising=False)
    with pytest.raises(OSError, match="No space left"):
        upload("contract.pdf")
    assert leftovers(db, folder) == []


def test_error_is_not_replaced_when_there_is_no_file_to_remove(upload, monkeypatch):
    def refuse(path, mode):
        raise PermissionError(path)

    monkeypatch.setattr(documents, "open", refuse, raising=False)
    with pytest.raises(PermissionError):
        upload("contract.pdf")


def test_file_stays_when_the_document_is_already_committed(db, upload):
    async def refresh(document):
        raise ConnectionError

    db.refresh = refresh
    with pytest.raises(ConnectionError):
        upload("contract.pdf")
    [document] = db.session.scalars(select(Document)).all()
    assert Path(document.file_path).exists()
