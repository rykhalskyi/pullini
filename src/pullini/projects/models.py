"""Project model.

A project represents a Git repository and the documentation folder within it
that Pullini presents as a read-only wiki (HLD §5). Git remains the source of
truth; this model only stores configuration.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.text import slugify

_SCP_LIKE_GIT_URL = re.compile(r"^[\w.-]+@[\w.-]+:[\w./-]+$")
_ALLOWED_SCHEMES = ("http://", "https://", "ssh://", "git://", "file://")

DEFAULT_UPDATE_INTERVAL_MINUTES = 480

# Slugs that would shadow the management URLs under /projects/ (T15).
RESERVED_SLUGS = frozenset({"manage", "create"})


def validate_git_url(value: str) -> None:
    """Accept common Git URL forms, including scp-like SSH syntax."""
    if value.startswith(_ALLOWED_SCHEMES) or _SCP_LIKE_GIT_URL.match(value):
        return
    raise ValidationError(
        "Enter a valid Git URL, e.g. https://host/repo.git or git@host:team/repo.git."
    )


class Project(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="projects",
        null=True,
        blank=True,
    )

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True, blank=True)
    description = models.TextField(blank=True)

    repo_url = models.CharField(max_length=500, validators=[validate_git_url])
    branch = models.CharField(max_length=200, default="main")
    docs_folder = models.CharField(
        max_length=200,
        default="docs",
        help_text="Path within the repository that contains the documentation.",
    )
    access_token = models.CharField(
        max_length=255,
        blank=True,
        help_text=(
            "Optional personal access token for cloning private repositories over HTTP(S). "
            "Stored in the database; prefer a fine-grained, read-only token scoped to this repo."
        ),
    )
    update_interval_minutes = models.PositiveIntegerField(
        default=DEFAULT_UPDATE_INTERVAL_MINUTES,
        validators=[MinValueValidator(1)],
        help_text="How often to synchronize from Git, in minutes.",
    )
    enabled = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name"],
                name="unique_project_name_per_user",
            ),
            models.UniqueConstraint(
                fields=["user", "repo_url", "docs_folder"],
                name="unique_project_source_per_user",
            ),
        ]
        indexes = [models.Index(fields=["user", "name"])]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._unique_slug()
        super().save(*args, **kwargs)

    def get_absolute_url(self) -> str:
        return reverse("projects:detail", kwargs={"slug": self.slug})

    def clean(self) -> None:
        super().clean()
        self.docs_folder = self.docs_folder.strip().strip("/")

    def _unique_slug(self) -> str:
        base = slugify(self.name) or "project"
        if base in RESERVED_SLUGS:
            base = f"{base}-project"
        slug = base
        suffix = 2
        existing = Project.objects.exclude(pk=self.pk)
        while existing.filter(slug=slug).exists():
            slug = f"{base}-{suffix}"
            suffix += 1
        return slug

    @property
    def display_url(self) -> str:
        """Repo URL with any embedded credentials masked, safe for public display."""
        try:
            parts = urlsplit(self.repo_url)
        except ValueError:
            return self.repo_url
        if "@" not in parts.netloc:
            return self.repo_url
        netloc = f"***@{parts.netloc.rpartition('@')[2]}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))

    @property
    def has_access_token(self) -> bool:
        """Whether a token is configured (never exposes the token itself)."""
        return bool(self.access_token)

    @property
    def update_interval_display(self) -> str:
        minutes = self.update_interval_minutes
        if minutes % 60 == 0:
            hours = minutes // 60
            return f"every {hours} hour{'s' if hours != 1 else ''}"
        return f"every {minutes} minute{'s' if minutes != 1 else ''}"


class SyncStatus(models.TextChoices):
    IDLE = "idle", "Idle"
    RUNNING = "running", "Running"
    OK = "ok", "OK"
    ERROR = "error", "Error"


class ProjectSyncState(models.Model):
    """Last known synchronization state for a project's local clone (HLD §7).

    Git remains the source of truth; this only records the outcome of the most
    recent attempt so the UI and health endpoint can report it.
    """

    project = models.OneToOneField(
        Project,
        on_delete=models.CASCADE,
        related_name="sync_state",
    )
    status = models.CharField(
        max_length=20,
        choices=SyncStatus.choices,
        default=SyncStatus.IDLE,
    )
    last_commit = models.CharField(max_length=64, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "project sync state"
        verbose_name_plural = "project sync states"

    def __str__(self) -> str:
        return f"{self.project.name}: {self.get_status_display()}"
