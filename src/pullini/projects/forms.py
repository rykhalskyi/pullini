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


def clean_access_token_value(value: str) -> str:
    """Strip a pasted token and reject embedded whitespace.

    A trailing newline or stray space silently breaks the HTTP Basic header, so
    normalize surrounding whitespace and refuse anything with whitespace inside.
    """
    token = (value or "").strip()
    if any(char.isspace() for char in token):
        raise forms.ValidationError("Access tokens must not contain spaces or line breaks.")
    return token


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
                attrs={"class": _INPUT, "autocomplete": "new-password"},
            ),
            "branch": forms.TextInput(attrs={"class": _INPUT}),
            "docs_folder": forms.TextInput(attrs={"class": _INPUT}),
            "update_interval_minutes": forms.NumberInput(attrs={"class": _INPUT}),
            "enabled": forms.CheckboxInput(
                attrs={"class": "size-4 rounded border-line text-brand focus:ring-brand/30"}
            ),
        }

    def clean_access_token(self) -> str:
        return clean_access_token_value(self.cleaned_data.get("access_token", ""))


class ProjectEditForm(ProjectForm):
    """Edit form for an existing project.

    Unlike the create form it never echoes the stored token back into the HTML.
    Leaving the token blank keeps the current value; checking ``clear_access_token``
    removes it (blank alone cannot mean "remove" because it already means "keep").
    """

    clear_access_token = forms.BooleanField(
        required=False,
        label="Remove stored token",
        help_text="Delete the saved token and clone this repository without credentials.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields[
            "access_token"
        ].help_text = "Leave blank to keep the token; tick below to remove it."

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
