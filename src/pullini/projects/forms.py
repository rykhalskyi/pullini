"""Project management form for the in-app owner page (T15).

Mirrors the fields an owner may configure; the owner is assigned by the view,
not chosen here.
"""

from __future__ import annotations

from django import forms

from pullini.projects.models import Project

_INPUT = (
    "w-full rounded-md border border-line bg-panel px-3 py-2 text-sm text-navy "
    "focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/30"
)


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = (
            "name",
            "description",
            "repo_url",
            "access_token",
            "branch",
            "docs_folder",
            "update_interval_minutes",
            "enabled",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT}),
            "description": forms.Textarea(attrs={"class": _INPUT, "rows": 3}),
            "repo_url": forms.TextInput(attrs={"class": _INPUT}),
            "access_token": forms.PasswordInput(
                render_value=True,
                attrs={"class": _INPUT, "autocomplete": "new-password"},
            ),
            "branch": forms.TextInput(attrs={"class": _INPUT}),
            "docs_folder": forms.TextInput(attrs={"class": _INPUT}),
            "update_interval_minutes": forms.NumberInput(attrs={"class": _INPUT}),
            "enabled": forms.CheckboxInput(
                attrs={"class": "size-4 rounded border-line text-brand focus:ring-brand/30"}
            ),
        }


class ProjectEditForm(ProjectForm):
    """Edit form for an existing project.

    Unlike the create form it never echoes the stored token back into the HTML,
    and leaving the token blank keeps the current value instead of clearing it.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        token = self.fields["access_token"]
        token.widget = forms.PasswordInput(attrs={"class": _INPUT, "autocomplete": "new-password"})
        token.help_text = "Leave blank to keep the current token."

    def clean_access_token(self) -> str:
        token = self.cleaned_data.get("access_token", "")
        if not token and self.instance.pk:
            return self.instance.access_token
        return token
