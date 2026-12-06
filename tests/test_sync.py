"""Synchronization tests using a local bare Git repository (no network)."""

from __future__ import annotations

import base64
import shutil
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from pullini.core.health import collect_status
from pullini.projects import git
from pullini.projects.git import git_env
from pullini.projects.models import Project, SyncStatus
from pullini.projects.sync import (
    SyncInProgress,
    is_due,
    repository_lock,
    repository_path,
    sync_project,
)

pytestmark = pytest.mark.django_db


def test_sync_clones_repository(project):
    state = sync_project(project, force=True)

    repo = repository_path(project)
    assert state.status == SyncStatus.OK
    assert state.last_error == ""
    assert state.last_commit
    assert state.last_success_at is not None
    assert (repo / ".git").is_dir()
    assert (repo / "docs" / "index.md").read_text() == "# Home\n"


def test_sync_uses_sparse_checkout(project):
    sync_project(project, force=True)

    repo = repository_path(project)
    assert (repo / "docs" / "index.md").exists()
    # Only the configured docs folder is checked out, not the rest of the repo.
    assert not (repo / "app").exists()
    assert git.is_sparse(repo)


def test_sync_falls_back_to_full_clone_when_filter_unsupported(project, monkeypatch):
    real_run_git = git.run_git

    def flaky(*args, **kwargs):
        if args and args[0] == "clone" and "--filter=blob:none" in args:
            raise git.GitError("server does not support filter")
        return real_run_git(*args, **kwargs)

    monkeypatch.setattr(git, "run_git", flaky)

    state = sync_project(project, force=True)

    repo = repository_path(project)
    assert state.status == SyncStatus.OK
    assert (repo / "docs" / "index.md").exists()
    # The whole branch is present after the fallback clone.
    assert (repo / "app" / "main.py").exists()
    assert not git.is_sparse(repo)


def test_sparse_checkout_follows_docs_folder(project, remote_repo):
    sync_project(project, force=True)

    remote_repo.write("guides/start.md", "# Start\n")
    project.docs_folder = "guides"
    project.save()

    sync_project(project, force=True)

    repo = repository_path(project)
    assert (repo / "guides" / "start.md").exists()
    assert not (repo / "docs").exists()
    assert not (repo / "app").exists()


def test_sync_reclones_when_remote_url_changes(project, remote_repo, tmp_path):
    sync_project(project, force=True)
    other = tmp_path / "other.git"
    shutil.copytree(remote_repo.bare, other)
    project.repo_url = f"file://{other}"
    project.save(update_fields=["repo_url"])

    state = sync_project(project, force=True)

    assert state.status == SyncStatus.OK
    assert git.remote_url(repository_path(project)) == f"file://{other}"


def test_sync_reclones_when_remote_url_cannot_be_read(project, remote_repo, monkeypatch):
    sync_project(project, force=True)

    def broken_remote_url(_repo):
        raise git.GitError("no origin")

    monkeypatch.setattr(git, "remote_url", broken_remote_url)

    state = sync_project(project, force=True)

    assert state.status == SyncStatus.OK


def test_sync_detects_new_commit(project, remote_repo):
    first = sync_project(project, force=True)

    remote_repo.commit("# Home\n\nMore.\n")
    second = sync_project(project, force=True)

    assert second.last_commit != first.last_commit
    assert (repository_path(project) / "docs" / "index.md").read_text() == "# Home\n\nMore.\n"


def test_sync_failure_records_error_and_keeps_last_clone(project, remote_repo):
    sync_project(project, force=True)
    shutil.rmtree(remote_repo.bare)

    state = sync_project(project, force=True)

    assert state.status == SyncStatus.ERROR
    assert state.last_error
    # The last good working tree is left in place (HLD §15).
    assert (repository_path(project) / "docs" / "index.md").exists()


def test_not_due_is_skipped(project, remote_repo):
    sync_project(project, force=True)
    shutil.rmtree(remote_repo.bare)

    state = sync_project(project, force=False)

    assert state.status == SyncStatus.OK


def test_force_bypasses_interval(project, remote_repo):
    sync_project(project, force=True)
    shutil.rmtree(remote_repo.bare)

    state = sync_project(project, force=True)

    assert state.status == SyncStatus.ERROR


def test_due_after_interval(project):
    state = sync_project(project, force=True)

    state.last_attempt_at = timezone.now() - timedelta(minutes=481)
    state.save()

    assert is_due(project, state) is True


def test_repository_lock_is_exclusive(project):
    with repository_lock(project), pytest.raises(SyncInProgress):  # noqa: SIM117
        with repository_lock(project):
            pass


def test_sync_projects_command(project):
    out = StringIO()

    call_command("sync_projects", "--force", stdout=out)

    assert project.sync_state.status == SyncStatus.OK
    assert "1 project(s)" in out.getvalue()


def test_git_env_is_non_interactive(monkeypatch):
    monkeypatch.delenv("GIT_TERMINAL_PROMPT", raising=False)
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)

    env = git_env()

    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]


def test_git_env_carries_access_token_as_http_header(monkeypatch):
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)

    env = git_env("ghp_secret")

    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.extraHeader"
    value = env["GIT_CONFIG_VALUE_0"]
    assert value.startswith("Authorization: Basic ")
    encoded = value.removeprefix("Authorization: Basic ")
    assert base64.b64decode(encoded).decode() == "x-access-token:ghp_secret"


def test_git_env_has_no_token_by_default(monkeypatch):
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)

    env = git_env()

    assert "GIT_CONFIG_COUNT" not in env
    assert "GIT_CONFIG_KEY_0" not in env


def test_git_env_appends_to_existing_config(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.pager")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "cat")

    env = git_env("ghp_secret")

    assert env["GIT_CONFIG_COUNT"] == "2"
    assert env["GIT_CONFIG_KEY_0"] == "core.pager"
    assert env["GIT_CONFIG_VALUE_0"] == "cat"
    assert env["GIT_CONFIG_KEY_1"] == "http.extraHeader"
    assert env["GIT_CONFIG_VALUE_1"].startswith("Authorization: Basic ")


def test_git_env_ignores_malformed_config_count(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_COUNT", "not-a-number")

    env = git_env("ghp_secret")

    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.extraHeader"


def test_sync_passes_access_token_to_clone(project, monkeypatch):
    project.access_token = "ghp_secret"
    project.save(update_fields=["access_token"])
    seen = {}
    real_clone = git.clone

    def recording_clone(*args, **kwargs):
        seen["access_token"] = kwargs.get("access_token")
        return real_clone(*args, **kwargs)

    monkeypatch.setattr(git, "clone", recording_clone)

    sync_project(project, force=True)

    assert seen["access_token"] == "ghp_secret"


def test_sync_passes_access_token_to_fetch(project, monkeypatch):
    sync_project(project, force=True)
    project.access_token = "ghp_secret"
    project.save(update_fields=["access_token"])
    seen = {}
    real_fetch = git.fetch_and_reset

    def recording_fetch(*args, **kwargs):
        seen["access_token"] = kwargs.get("access_token")
        return real_fetch(*args, **kwargs)

    monkeypatch.setattr(git, "fetch_and_reset", recording_fetch)

    sync_project(project, force=True)

    assert seen["access_token"] == "ghp_secret"


def test_health_reports_last_sync(project):
    sync_project(project, force=True)

    assert collect_status()["last_sync"] is not None


def test_repository_path_is_namespaced_by_owner(project):
    assert repository_path(project).parent.name == str(project.user_id)
    assert repository_path(project).name == project.slug


def test_clone_is_removed_when_project_deleted(project, django_capture_on_commit_callbacks):
    sync_project(project, force=True)
    repo = repository_path(project)

    with django_capture_on_commit_callbacks(execute=True):
        project.delete()

    assert not repo.exists()


def test_deleting_owner_cascades_projects_and_clone(
    project, owner, django_capture_on_commit_callbacks
):
    sync_project(project, force=True)
    repo = repository_path(project)

    with django_capture_on_commit_callbacks(execute=True):
        owner.delete()

    assert not Project.objects.filter(pk=project.pk).exists()
    assert not repo.exists()
