# SPDX-License-Identifier: Apache-2.0
"""#92: the site step hands its token to every one of its three viewer lookups.

The publication registry, the trusted-viewers file and the historical-viewers file are each
loaded from run_site_action. The publication registry load is the first lookup of the docs
deploy, so a call that forgets the token fails there before anything else runs.
"""

import json

import pytest

import site_action
import trusted_viewer
from test_site_action_site_command import _env, _fake_reporter

TOKEN = "wiring-test-token"


def _run(tmp_path, monkeypatch, env):
    calls = []

    def fake_load_viewers(filename, declarations=(), **kwargs):
        calls.append((str(filename).rsplit("/", 1)[-1], kwargs.get("publication", False), kwargs))
        return []

    def fake_load_history_viewers(filename, token=None):
        calls.append((str(filename).rsplit("/", 1)[-1], "history", {"token": token}))
        return []

    monkeypatch.setattr(trusted_viewer, "load_viewers", fake_load_viewers)
    monkeypatch.setattr(trusted_viewer, "load_history_viewers", fake_load_history_viewers)
    monkeypatch.setattr(trusted_viewer, "validate_history", lambda *args, **kwargs: None)
    bin_dir, _ = _fake_reporter(tmp_path)
    (tmp_path / "runs").mkdir()
    publication = tmp_path / "publication.json"
    publication.write_text(json.dumps({"viewer_registry": "registry.json"}), encoding="utf-8")
    base = _env(
        tmp_path,
        bin_dir,
        INPUT_PUBLICATION_APPROVAL=str(publication),
        INPUT_TRUSTED_VIEWERS=str(tmp_path / "trusted.json"),
        INPUT_HISTORICAL_VIEWERS=str(tmp_path / "history.json"),
    )
    site_action.run_site_action({**base, **env})
    return calls


@pytest.mark.parametrize("name", ["INPUT_GITHUB_TOKEN", "GITHUB_TOKEN"])
def test_each_of_the_three_viewer_lookups_receives_the_token(tmp_path, monkeypatch, name):
    calls = _run(tmp_path, monkeypatch, {name: TOKEN})
    assert [(file, kind) for file, kind, _ in calls] == [
        ("registry.json", True),
        ("trusted.json", False),
        ("history.json", "history"),
    ]
    assert [kwargs["token"] for _, _, kwargs in calls] == [TOKEN, TOKEN, TOKEN]


def test_without_a_token_each_lookup_gets_none(tmp_path, monkeypatch):
    calls = _run(tmp_path, monkeypatch, {})
    assert len(calls) == 3
    assert [kwargs.get("token") for _, _, kwargs in calls] == [None, None, None]


def test_the_token_value_is_not_written_to_the_output(tmp_path, monkeypatch, capsys):
    _run(tmp_path, monkeypatch, {"INPUT_GITHUB_TOKEN": TOKEN})
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
