"""Upload rules and private storage."""

import io
import stat
import zipfile

import pytest
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404

from files.models import StoredFile
from files.rules import MAX_SIZE, check_upload
from files.services import delete_file, download, file_transaction

PDF = b"%PDF-1.7 contents"


def stored_paths(folder):
    return [path for path in folder.rglob("*") if path.is_file()]


def zip_head():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", "a")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "name, head, content_type",
    [
        ("notes.PDF", PDF, "application/pdf"),
        ("old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/msword"),
        ("data.zip", zip_head(), "application/zip"),
        ("photo.jpg", b"\xff\xd8\xff\xe0", "image/jpeg"),
        ("ünïcode.txt", "çalışma".encode(), "text/plain"),
        ("windows.txt", "text".encode("utf-16"), "text/plain"),
    ],
)
def test_allowed_uploads(name, head, content_type):
    assert check_upload(name, len(head), head) == content_type


@pytest.mark.parametrize(
    "name, size, head, message",
    [
        ("page.html", 9, b"<script>", "not allowed"),
        ("image.svg", 9, b"<svg>", "not allowed"),
        ("macro.docm", 9, b"PK\x03\x04", "not allowed"),
        ("notes.pdf.exe", 9, PDF, "not allowed"),
        ("noextension", 9, PDF, "not allowed"),
        ("page.pdf", 9, b"<html>", "do not look like"),
        ("program.txt", 9, b"MZ\x00\x01", "do not look like"),
        ("big.pdf", MAX_SIZE + 1, PDF, "larger than 20 MB"),
        ("empty.txt", 0, b"", "empty"),
    ],
)
def test_refused_uploads(name, size, head, message):
    with pytest.raises(ValidationError, match=message):
        check_upload(name, size, head)


@pytest.mark.django_db
def test_file_is_stored_privately_and_downloaded_as_an_attachment(upload_folder):
    with file_transaction() as store:
        stored = store(SimpleUploadedFile("notes.pdf", PDF, content_type="text/html"))
    [path] = stored_paths(upload_folder)
    assert "notes" not in str(path.relative_to(upload_folder))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    response = download(stored)
    assert b"".join(response.streaming_content) == PDF
    assert response["Content-Type"] == "application/pdf"
    assert response["Content-Disposition"] == 'attachment; filename="notes.pdf"'


@pytest.mark.django_db
def test_failed_transaction_leaves_nothing_behind(upload_folder):
    with pytest.raises(RuntimeError), file_transaction() as store:
        store(SimpleUploadedFile("notes.pdf", PDF))
        assert stored_paths(upload_folder)
        raise RuntimeError
    assert not stored_paths(upload_folder)
    assert not StoredFile.objects.exists()


@pytest.mark.django_db
def test_contents_are_deleted_only_after_commit(
    upload_folder, django_capture_on_commit_callbacks
):
    with file_transaction() as store:
        stored = store(SimpleUploadedFile("notes.pdf", PDF))
    with django_capture_on_commit_callbacks(execute=True):
        delete_file(stored)
        assert stored_paths(upload_folder)
    assert not stored_paths(upload_folder)


@pytest.mark.django_db
def test_missing_contents_give_not_found(upload_folder):
    with file_transaction() as store:
        stored = store(SimpleUploadedFile("notes.pdf", PDF))
    stored_paths(upload_folder)[0].unlink()
    with pytest.raises(Http404):
        download(stored)


@pytest.mark.django_db(transaction=True)
def test_new_file_survives_when_the_old_one_cannot_be_deleted(upload_folder, monkeypatch):
    with file_transaction() as store:
        old = store(SimpleUploadedFile("old.pdf", PDF))
    storage, old_name = old.file.storage, old.file.name
    really_delete = FileSystemStorage.delete

    def fail_for_old_file(self, name):
        if name == old_name:
            raise PermissionError
        really_delete(self, name)

    monkeypatch.setattr(FileSystemStorage, "delete", fail_for_old_file)
    with file_transaction() as store:
        new = store(SimpleUploadedFile("new.pdf", PDF))
        delete_file(old)
    assert list(StoredFile.objects.all()) == [new]
    assert storage.exists(new.file.name)


@pytest.mark.django_db
def test_partly_written_file_is_removed(upload_folder, monkeypatch):
    def disk_full(self, name, contents):
        path = upload_folder / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"%PDF")
        raise OSError("No space left on device")

    monkeypatch.setattr(FileSystemStorage, "_save", disk_full)
    with pytest.raises(OSError, match="No space"), file_transaction() as store:
        store(SimpleUploadedFile("notes.pdf", PDF))
    assert not stored_paths(upload_folder)
    assert not StoredFile.objects.exists()
