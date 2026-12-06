"""Admin configuration for projects.

Project management (add/configure/delete/refresh) is exposed through Django's
built-in admin, which is gated to the single admin role. Wiki pages stay
read-only (HLD §4).

Slugs are globally unique (D-51), so the admin does not prepopulate the slug
from the name: leaving it blank lets ``Project.save`` derive a collision-free
slug, which avoids the cross-owner "same name" clash the superuser would hit
while editing every owner's projects (D-52).
"""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages

from pullini.projects.forms import clean_access_token_value
from pullini.projects.models import Project, SyncStatus
from pullini.projects.sync import sync_project


class ProjectAdminForm(forms.ModelForm):
    """Mask the token in the admin and keep the stored value when left blank."""

    access_token = forms.CharField(
        required=False,
        label="Access token",
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"autocomplete": "new-password"},
        ),
        help_text=(
            "Optional token for private repositories over HTTP(S). "
            "Leave blank to keep the current token, or tick the box to remove it."
        ),
    )
    clear_access_token = forms.BooleanField(
        required=False,
        label="Remove stored token",
        help_text="Delete the saved token and clone this repository without credentials.",
    )

    class Meta:
        model = Project
        fields = (
            "user",
            "name",
            "slug",
            "description",
            "enabled",
            "repo_url",
            "access_token",
            "branch",
            "docs_folder",
            "update_interval_minutes",
        )

    def clean_access_token(self) -> str:
        token = clean_access_token_value(self.cleaned_data.get("access_token", ""))
        if not token and self.instance.pk:
            return self.instance.access_token
        return token

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("clear_access_token"):
            cleaned["access_token"] = ""
        return cleaned


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    form = ProjectAdminForm
    list_display = (
        "name",
        "user",
        "branch",
        "docs_folder",
        "update_interval_minutes",
        "enabled",
        "sync_status",
        "updated_at",
    )
    list_filter = ("enabled", "user")
    list_editable = ("enabled",)
    search_fields = ("name", "repo_url", "docs_folder")
    readonly_fields = ("created_at", "updated_at")
    actions = ("refresh_now",)
    fieldsets = (
        (None, {"fields": ("user", "name", "slug", "description", "enabled")}),
        (
            "Git source",
            {
                "fields": (
                    "repo_url",
                    "access_token",
                    "clear_access_token",
                    "branch",
                    "docs_folder",
                )
            },
        ),
        ("Synchronization", {"fields": ("update_interval_minutes",)}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )

    @admin.display(description="Sync")
    def sync_status(self, obj: Project) -> str:
        state = getattr(obj, "sync_state", None)
        return state.get_status_display() if state else "-"

    @admin.action(description="Refresh now (synchronize from Git)")
    def refresh_now(self, request, queryset) -> None:
        synced = failed = 0
        for project in queryset:
            state = sync_project(project, force=True)
            if state.status == SyncStatus.ERROR:
                failed += 1
                self.message_user(
                    request,
                    f"{project.name}: {state.last_error}",
                    level=messages.ERROR,
                )
            else:
                synced += 1
        if synced:
            self.message_user(request, f"Synchronized {synced} project(s).")
