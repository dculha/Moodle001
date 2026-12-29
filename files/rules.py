"""Domain rules, testable without a database."""

from pathlib import PurePath

from django.core.exceptions import ValidationError

MAX_SIZE = 20 * 1024 * 1024
HEAD_SIZE = 1024  # how much of the file check_upload needs to see

_ZIP = (b"PK\x03\x04", b"PK\x05\x06")
_OLD_OFFICE = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)
_OPENXML = "application/vnd.openxmlformats-officedocument."
_OPENDOCUMENT = "application/vnd.oasis.opendocument."

# Extension: content type, and how the file must begin (None for plain text).
ALLOWED_TYPES = {
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".doc": ("application/msword", _OLD_OFFICE),
    ".xls": ("application/vnd.ms-excel", _OLD_OFFICE),
    ".ppt": ("application/vnd.ms-powerpoint", _OLD_OFFICE),
    ".docx": (f"{_OPENXML}wordprocessingml.document", _ZIP),
    ".xlsx": (f"{_OPENXML}spreadsheetml.sheet", _ZIP),
    ".pptx": (f"{_OPENXML}presentationml.presentation", _ZIP),
    ".odt": (f"{_OPENDOCUMENT}text", _ZIP),
    ".ods": (f"{_OPENDOCUMENT}spreadsheet", _ZIP),
    ".odp": (f"{_OPENDOCUMENT}presentation", _ZIP),
    ".txt": ("text/plain", None),
    ".csv": ("text/csv", None),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".zip": ("application/zip", _ZIP),
}


def check_upload(name, size, head):
    """Return the content type of an acceptable upload. The browser's own claim
    about the type is ignored."""
    extension = PurePath(name).suffix.lower()
    if extension not in ALLOWED_TYPES:
        allowed = ", ".join(key.removeprefix(".").upper() for key in ALLOWED_TYPES)
        raise ValidationError(f"This type of file is not allowed. Allowed types: {allowed}.")
    if size > MAX_SIZE:
        raise ValidationError(f"The file is larger than {MAX_SIZE // 1024 // 1024} MB.")
    if size == 0:
        raise ValidationError("The file is empty.")
    content_type, signatures = ALLOWED_TYPES[extension]
    if signatures is None:
        is_utf16 = head.startswith((b"\xff\xfe", b"\xfe\xff"))
        matches = is_utf16 or b"\0" not in head
    else:
        matches = head.startswith(signatures)
    if not matches:
        raise ValidationError(f"The contents do not look like a {extension[1:].upper()} file.")
    return content_type
