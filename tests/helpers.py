from django.contrib.auth import get_user_model
from django.urls import reverse


def make_user(name, **extra):
    return get_user_model().objects.create_user(f"{name.lower()}@example.com", name, **extra)


def url(name, *args):
    return reverse(name, args=args)
