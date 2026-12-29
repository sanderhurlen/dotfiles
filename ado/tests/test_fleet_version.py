"""When fleet says there is a new version of itself."""

import subprocess

import pytest

from ado import load


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
    git("init")
    (tmp_path / "code").write_text("1")
    (tmp_path / "other").write_text("1")
    git("add", ".")
    git("commit", "-m", "one")
    return tmp_path, git


def test_new_only_once_the_change_is_committed(repo):
    root, git = repo
    v = load("fleet").Version(str(root), [str(root / "code")])
    assert not v.newer()
    (root / "code").write_text("2")
    assert not v.newer()
    git("commit", "-am", "two")
    assert v.newer()


def test_other_files_and_committing_what_already_runs_are_not_new(repo):
    root, git = repo
    (root / "code").write_text("2")
    v = load("fleet").Version(str(root), [str(root / "code")])
    (root / "other").write_text("2")
    git("commit", "-am", "two")
    assert not v.newer()


def test_watches_itself_and_the_bins_it_loads():
    names = {f.rsplit("/", 1)[1] for f in load("fleet").Version().files}
    assert {"fleet", "wp", "wr", "solar.py"} <= names
