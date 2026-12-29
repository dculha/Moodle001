import uuid

from django.db import models


def random_path(instance, filename):
    """Never use the uploaded name on disk."""
    name = uuid.uuid4().hex
    return f"{name[:2]}/{name}"


class StoredFile(models.Model):
    """A private file. Whoever refers to it must check permission before serving it."""

    file = models.FileField(upload_to=random_path)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.original_name
