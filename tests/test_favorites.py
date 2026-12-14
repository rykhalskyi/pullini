"""Favorites model, star toggle, list and home-page tests (E6, D-26)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from pullini.favorites.models import Favorite
from pullini.projects.models import Project
from pullini.wiki.models import Page

pytestmark = pytest.mark.django_db


def make_user(username: str = "reader"):
    return get_user_model().objects.create_user(username=username, password="s3cret-pass")


def make_project(name: str = "Payments", *, enabled: bool = True, user=None) -> Project:
    return Project.objects.create(
        name=name,
        repo_url="https://git.example.com/payments.git",
        enabled=enabled,
        user=user,
    )


def make_page(project: Project, path: str = "guide/setup.md", **kwargs) -> Page:
    defaults = {
        "url_path": path.rsplit(".", 1)[0],
        "title": path,
        "content": "# Page",
        "html": "<h1>Page</h1>",
        "plain_text": "Page",
        "content_hash": f"hash-{path}",
    }
    defaults.update(kwargs)
    return Page.objects.create(project=project, path=path, **defaults)


def test_favorite_is_unique_per_user_page():
    user = make_user()
    page = make_page(make_project())
    Favorite.objects.create(user=user, page=page)

    with pytest.raises(IntegrityError), transaction.atomic():
        Favorite.objects.create(user=user, page=page)


def test_toggle_requires_login(client):
    page = make_page(make_project())

    response = client.post(reverse("favorites:toggle", args=[page.pk]))

    assert response.status_code == 302
    assert response.url.startswith("/login/")


def test_toggle_rejects_get(client):
    client.force_login(make_user())
    page = make_page(make_project())

    assert client.get(reverse("favorites:toggle", args=[page.pk])).status_code == 405


def test_toggle_adds_and_removes(client):
    user = make_user()
    page = make_page(make_project(user=user))
    client.force_login(user)

    first = client.post(reverse("favorites:toggle", args=[page.pk]))
    assert first.status_code == 302
    assert Favorite.objects.filter(user=user, page=page).exists()

    second = client.post(reverse("favorites:toggle", args=[page.pk]))
    assert second.status_code == 302
    assert not Favorite.objects.filter(user=user, page=page).exists()


def test_htmx_toggle_returns_partial(client):
    user = make_user()
    page = make_page(make_project(user=user))
    client.force_login(user)

    response = client.post(
        reverse("favorites:toggle", args=[page.pk]),
        HTTP_HX_REQUEST="true",
    )

    assert response.status_code == 200
    assert b"Favorited" in response.content
    assert f"favorite-star-{page.pk}".encode() in response.content


def test_favorites_list_requires_login(client):
    response = client.get(reverse("favorites:list"))

    assert response.status_code == 302
    assert response.url.startswith("/login/")


def test_favorites_list_shows_only_own_favorites(client):
    user = make_user()
    other = make_user("other")
    project = make_project(user=user)
    mine = make_page(project, path="mine.md", title="Mine")
    theirs = make_page(project, path="theirs.md", title="Theirs")
    Favorite.objects.create(user=user, page=mine)
    Favorite.objects.create(user=other, page=theirs)
    client.force_login(user)

    content = client.get(reverse("favorites:list")).content

    assert b"Mine" in content
    assert b"Theirs" not in content


def test_home_shows_only_six_most_recent_favorites(client):
    user = make_user()
    project = make_project(user=user)
    client.force_login(user)
    pages = [make_page(project, path=f"p{i}.md", title=f"Page {i}") for i in range(7)]
    now = timezone.now()
    for i, page in enumerate(pages):
        favorite = Favorite.objects.create(user=user, page=page)
        Favorite.objects.filter(pk=favorite.pk).update(created_at=now + timedelta(minutes=i))

    content = client.get(reverse("home")).content

    assert b"Page 6" in content
    assert b"Page 1" in content
    assert b"Page 0" not in content


def test_wiki_page_reflects_favorite_state(client):
    user = make_user()
    project = make_project(user=user)
    page = make_page(project, path="index.md", title="Home")
    Favorite.objects.create(user=user, page=page)
    client.force_login(user)

    content = client.get(reverse("wiki:page", args=[project.slug, page.url_path])).content

    assert b"Favorited" in content


def test_wiki_page_shows_unfavorited_star(client):
    user = make_user()
    project = make_project(user=user)
    page = make_page(project, path="index.md", title="Home")
    client.force_login(user)

    content = client.get(reverse("wiki:page", args=[project.slug, page.url_path])).content

    assert b"Favorited" not in content
    assert b"Favorite" in content


def test_toggle_rejects_page_in_another_users_project(client):
    user = make_user()
    other = make_user("other")
    page = make_page(make_project(user=other), path="secret.md", title="Secret")
    client.force_login(user)

    response = client.post(reverse("favorites:toggle", args=[page.pk]))

    assert response.status_code == 404
    assert not Favorite.objects.filter(user=user, page=page).exists()


def test_favorites_list_hides_pages_from_other_users_projects(client):
    user = make_user()
    other = make_user("other")
    page = make_page(make_project(user=other), path="index.md", title="Hidden Later")
    Favorite.objects.create(user=user, page=page)
    client.force_login(user)

    content = client.get(reverse("favorites:list")).content

    assert b"Hidden Later" not in content


def test_home_hides_favorites_from_other_users_projects(client):
    user = make_user()
    other = make_user("other")
    page = make_page(make_project(user=other), path="index.md", title="Hidden Later")
    Favorite.objects.create(user=user, page=page)
    client.force_login(user)

    content = client.get(reverse("home")).content

    assert b"Hidden Later" not in content


def test_owner_can_favorite_page_in_disabled_project(client):
    user = make_user()
    project = make_project(enabled=False, user=user)
    page = make_page(project, path="secret.md", title="Secret")
    client.force_login(user)

    response = client.post(reverse("favorites:toggle", args=[page.pk]))

    assert response.status_code == 302
    assert Favorite.objects.filter(user=user, page=page).exists()


# --- artifact favorites -------------------------------------------------------


def make_artifact(user, *, title: str = "Release notes", slug: str = "release-notes", **kwargs):
    from pullini.artifacts.models import Artifact

    return Artifact.objects.create(
        user=user,
        title=title,
        slug=slug,
        content="# Notes",
        html="<h1>Notes</h1>",
        plain_text="Notes",
        content_hash=f"hash-{slug}",
        **kwargs,
    )


def test_favorite_artifact_is_unique_per_user():
    user = make_user()
    artifact = make_artifact(user)
    Favorite.objects.create(user=user, artifact=artifact)

    with pytest.raises(IntegrityError), transaction.atomic():
        Favorite.objects.create(user=user, artifact=artifact)


def test_favorite_requires_exactly_one_target():
    user = make_user()
    artifact = make_artifact(user)
    with pytest.raises(IntegrityError), transaction.atomic():
        Favorite.objects.create(user=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        Favorite.objects.create(
            user=user,
            page=make_page(make_project(user=user)),
            artifact=artifact,
        )


def test_artifact_toggle_requires_login(client):
    user = make_user()
    artifact = make_artifact(user)

    response = client.post(reverse("favorites:artifact_toggle", args=[artifact.slug]))

    assert response.status_code == 302
    assert response.url.startswith("/login/")


def test_artifact_toggle_rejects_get(client):
    user = make_user()
    artifact = make_artifact(user)
    client.force_login(user)

    assert client.get(reverse("favorites:artifact_toggle", args=[artifact.slug])).status_code == 405


def test_artifact_toggle_adds_and_removes(client):
    user = make_user()
    artifact = make_artifact(user)
    client.force_login(user)

    first = client.post(reverse("favorites:artifact_toggle", args=[artifact.slug]))
    assert first.status_code == 302
    assert Favorite.objects.filter(user=user, artifact=artifact).exists()

    second = client.post(reverse("favorites:artifact_toggle", args=[artifact.slug]))
    assert second.status_code == 302
    assert not Favorite.objects.filter(user=user, artifact=artifact).exists()


def test_artifact_htmx_toggle_returns_partial(client):
    user = make_user()
    artifact = make_artifact(user)
    client.force_login(user)

    response = client.post(
        reverse("favorites:artifact_toggle", args=[artifact.slug]),
        HTTP_HX_REQUEST="true",
    )

    assert response.status_code == 200
    assert b"Favorited" in response.content
    assert f"favorite-star-artifact-{artifact.slug}".encode() in response.content


def test_toggle_rejects_artifact_of_another_user(client):
    user = make_user()
    other = make_user("other")
    artifact = make_artifact(other)
    client.force_login(user)

    response = client.post(reverse("favorites:artifact_toggle", args=[artifact.slug]))

    assert response.status_code == 404
    assert not Favorite.objects.filter(user=user, artifact=artifact).exists()


def test_artifact_detail_reflects_favorite_state(client):
    user = make_user()
    artifact = make_artifact(user)
    Favorite.objects.create(user=user, artifact=artifact)
    client.force_login(user)

    content = client.get(artifact.get_absolute_url()).content

    assert b"Favorited" in content


def test_artifact_detail_shows_unfavorited_star(client):
    user = make_user()
    artifact = make_artifact(user)
    client.force_login(user)

    content = client.get(artifact.get_absolute_url()).content

    assert b"Favorited" not in content
    assert b"Favorite" in content


def test_favorites_list_shows_pages_and_artifacts_with_distinction(client):
    user = make_user()
    project = make_project(name="Payments", user=user)
    page = make_page(project, path="guide.md", title="Guide")
    artifact = make_artifact(user, title="Release notes")
    Favorite.objects.create(user=user, page=page)
    Favorite.objects.create(user=user, artifact=artifact)
    client.force_login(user)

    content = client.get(reverse("favorites:list")).content.decode()

    assert "Guide" in content
    assert "Payments" in content
    assert "Release notes" in content
    assert "Artifact" in content
    assert artifact.get_absolute_url() in content


def test_favorites_list_hides_other_users_artifacts(client):
    user = make_user()
    other = make_user("other")
    artifact = make_artifact(other, title="Hidden artifact")
    Favorite.objects.create(user=user, artifact=artifact)
    client.force_login(user)

    content = client.get(reverse("favorites:list")).content

    assert b"Hidden artifact" not in content


def test_home_shows_recent_artifact_favorite_with_label(client):
    user = make_user()
    artifact = make_artifact(user, title="Release notes")
    Favorite.objects.create(user=user, artifact=artifact)
    client.force_login(user)

    content = client.get(reverse("home")).content.decode()

    assert "Release notes" in content
    assert "Artifact" in content
    assert artifact.get_absolute_url() in content


def test_home_hides_artifacts_of_other_users(client):
    user = make_user()
    other = make_user("other")
    artifact = make_artifact(other, title="Hidden artifact")
    Favorite.objects.create(user=user, artifact=artifact)
    client.force_login(user)

    content = client.get(reverse("home")).content

    assert b"Hidden artifact" not in content


def test_artifact_htmx_toggle_removes_favorite_and_renders_unstarred(client):
    user = make_user()
    artifact = make_artifact(user)
    Favorite.objects.create(user=user, artifact=artifact)
    client.force_login(user)

    response = client.post(
        reverse("favorites:artifact_toggle", args=[artifact.slug]),
        HTTP_HX_REQUEST="true",
    )

    assert response.status_code == 200
    assert b"Favorited" not in response.content
    assert b"Favorite" in response.content
    assert not Favorite.objects.filter(user=user, artifact=artifact).exists()


def test_favorites_list_toggle_round_trip(client):
    user = make_user()
    artifact = make_artifact(user)
    client.force_login(user)

    add = client.post(
        reverse("favorites:artifact_toggle", args=[artifact.slug]),
        {"next": reverse("favorites:list")},
        HTTP_HX_REQUEST="true",
    )
    assert add.status_code == 200
    assert b"Favorited" in add.content

    listing = client.get(reverse("favorites:list")).content.decode()
    assert "Release notes" in listing
    assert "Artifact" in listing
    assert "Favorited" in listing

    remove = client.post(
        reverse("favorites:artifact_toggle", args=[artifact.slug]),
        {"next": reverse("favorites:list")},
        HTTP_HX_REQUEST="true",
    )
    assert remove.status_code == 200
    assert b"Favorited" not in remove.content
    assert b"Favorite" in remove.content
    assert not Favorite.objects.filter(user=user, artifact=artifact).exists()
