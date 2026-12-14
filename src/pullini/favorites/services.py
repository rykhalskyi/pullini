"""Query helpers shared by the favorites views and the pages that embed a star."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from pullini.favorites.models import Favorite
from pullini.projects.access import visible_projects

HOME_FAVORITES_LIMIT = 6


def visible_favorites(user) -> QuerySet[Favorite]:
    """The user's favorites whose target is still visible to them."""
    if not user.is_authenticated:
        return Favorite.objects.none()
    return (
        Favorite.objects.filter(user=user)
        .filter(Q(page__project__in=visible_projects(user)) | Q(artifact__user=user))
        .select_related("page", "page__project", "artifact")
        .order_by("-created_at")
    )


def recent_favorites(user, limit: int = HOME_FAVORITES_LIMIT) -> QuerySet[Favorite]:
    """The user's most recently starred pages and artifacts, newest first."""
    return visible_favorites(user)[:limit]


def is_favorite(user, page) -> bool:
    if not user.is_authenticated:
        return False
    return Favorite.objects.filter(user=user, page=page).exists()


def is_artifact_favorite(user, artifact) -> bool:
    if not user.is_authenticated:
        return False
    return Favorite.objects.filter(user=user, artifact=artifact).exists()
