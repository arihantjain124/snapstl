"""0.44.3 (owner): the repository moved to snapmagicians/3DFactory (private). A copy following the old
arihantjain124/snapstl switches by itself; a missing GitHub sign-in is said plainly, never a hanging prompt."""
import subprocess

import pytest

from snapstl import updater


@pytest.fixture
def repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    monkeypatch.setattr(updater, "ROOT", tmp_path)
    return tmp_path


def origin():
    return updater._git("remote", "get-url", "origin").stdout.strip()


@pytest.mark.parametrize("old", ["https://github.com/arihantjain124/snapstl.git",
                                 "https://github.com/ArihantJain124/SnapSTL", "git@github.com:arihantjain124/snapstl.git"])
def test_an_old_copy_follows_the_new_repository(repo, old):
    updater._git("remote", "add", "origin", old)
    assert updater._move_origin() is True
    assert origin() == "https://github.com/snapmagicians/3DFactory.git"
    assert updater._move_origin() is False  # once


def test_another_repository_is_left_alone(repo):
    updater._git("remote", "add", "origin", "git@github.com:snapmagicians/3DFactory.git")
    assert updater._move_origin() is False and origin() == "git@github.com:snapmagicians/3DFactory.git"


def test_no_password_prompt_from_the_service(monkeypatch):
    got = {}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: got.update(k) or subprocess.CompletedProcess(a, 0, "", ""))
    updater._git("status")
    assert got["env"]["GIT_TERMINAL_PROMPT"] == "0"


def test_missing_sign_in_is_said_plainly(repo, monkeypatch):
    updater._git("remote", "add", "origin", "https://github.com/arihantjain124/snapstl.git")
    monkeypatch.setattr(updater, "_fetch", lambda: subprocess.CompletedProcess(
        [], 128, "", "fatal: could not read Username for 'https://github.com': terminal prompts disabled\n"))
    r = updater.check()
    assert r["moved"] is True and "GitHub sign-in" in r["error"] and "3DFactory" in r["error"]
    assert updater._needs_sign_in("remote: Repository not found.") and not updater._needs_sign_in("timed out")


def test_installers_and_readme_point_at_the_new_repository():
    for f in ("scripts/install-mac.sh", "scripts/windows/install-windows.ps1", "README.md"):
        s = open(f, encoding="utf-8").read()
        assert "snapmagicians/3DFactory" in s, f
        assert "raw.githubusercontent.com/arihantjain124" not in s, f
