"""Storing and serving private files.

This module knows nothing about courses, so its callers check permissions.
"""

import hashlib
import logging
from contextlib import contextmanager

from django.db import transaction
from django.http import FileResponse, Http404

from .models import StoredFile, random_path
from .rules import HEAD_SIZE, check_upload

logger = logging.getLogger(__name__)


@contextmanager
def file_transaction():
    """A transaction that yields a function for storing uploads and duplicating stored
    files, and removes them from disk again if the transaction fails."""
    storage = StoredFile._meta.get_field("file").storage
    names = []

    def store(upload):
        if isinstance(upload, StoredFile):
            return duplicate(upload)
        upload.seek(0)
        head = upload.read(HEAD_SIZE)
        upload.seek(0)
        content_type = check_upload(upload.name, upload.size, head)
        return save(upload, upload.name, content_type, upload.size)

    def duplicate(stored_file):
        """Not checked again: it was accepted when it was uploaded."""
        with stored_file.file.open("rb") as contents:
            return save(
                contents, stored_file.original_name, stored_file.content_type, stored_file.size
            )

    def save(contents, original_name, content_type, size):
        name = random_path(None, original_name)
        names.append(name)  # before writing, so that a partial file is removed too
        return StoredFile.objects.create(
            file=storage.save(name, contents),
            original_name=original_name,
            content_type=content_type,
            size=size,
        )

    try:
        with transaction.atomic():
            yield store
    except BaseException:
        for name in names:
            _delete_contents(storage, name)
        raise


def is_same_file(stored_file, upload):
    """Whether an upload has the name and contents of a stored file."""
    if (upload.name, upload.size) != (stored_file.original_name, stored_file.size):
        return False
    try:
        with stored_file.file.open("rb") as contents:
            stored = hashlib.file_digest(contents, "sha256").digest()
    except FileNotFoundError:
        return False  # so that uploading it again repairs it
    uploaded = hashlib.sha256()
    for chunk in upload.chunks():
        uploaded.update(chunk)
    return stored == uploaded.digest()


def delete_file(stored_file):
    """Delete the record now, and the contents once the transaction has succeeded."""
    storage, name = stored_file.file.storage, stored_file.file.name
    stored_file.delete()
    transaction.on_commit(lambda: _delete_contents(storage, name))


def _delete_contents(storage, name):
    """Only log a failure: a leftover file is harmless, but raising here would
    make a change that was already saved look as if it had failed."""
    try:
        storage.delete(name)
    except OSError:
        logger.exception("Could not delete the stored contents %s", name)


def download(stored_file):
    """Always an attachment, so uploaded content never runs inside the site."""
    try:
        contents = stored_file.file.open("rb")
    except FileNotFoundError:
        logger.error("The contents of stored file %s are missing", stored_file.pk)
        raise Http404("File not found.") from None
    return FileResponse(
        contents,
        as_attachment=True,
        filename=stored_file.original_name,
        content_type=stored_file.content_type,
    )
