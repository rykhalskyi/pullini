"""Per-user favorites of generated wiki pages and owned artifacts (E6, D-26).

A favorite references either the derived ``Page`` row (stable across content
updates because generation uses ``update_or_create`` keyed by ``(project, path)``)
or an owned ``Artifact``. When the target disappears, its favorites cascade
away. Page favorites stay hidden if the page's project becomes invisible.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q


class Favorite(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favorites",
    )
    page = models.ForeignKey(
        "wiki.Page",
        on_delete=models.CASCADE,
        related_name="favorited_by",
        null=True,
        blank=True,
    )
    artifact = models.ForeignKey(
        "artifacts.Artifact",
        on_delete=models.CASCADE,
        related_name="favorited_by",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "page"],
                name="unique_favorite_per_user_page",
            ),
            models.UniqueConstraint(
                fields=["user", "artifact"],
                name="unique_favorite_per_user_artifact",
            ),
            models.CheckConstraint(
                condition=(
                    Q(page__isnull=False, artifact__isnull=True)
                    | Q(page__isnull=True, artifact__isnull=False)
                ),
                name="favorite_exactly_one_target",
            ),
        ]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.user}:{self.page or self.artifact}"
