# SPDX-License-Identifier: Apache-2.0
"""The action checks the reports tree again after it composes a viewer, and only then.

`site` already checked the tree it wrote. A composed viewer page changes that tree, so a problem
found afterwards must stop the build, and an untouched tree must not be checked a second time.
"""

from __future__ import annotations

import pytest

import site_action
from test_site_action_viewer_expiry import OWNER, _setup


def _count_checks(monkeypatch, issues):
    import livingproof_capability_report.site as reporter_site

    calls: list[tuple[tuple, dict]] = []

    def check(*args, **kwargs):
        calls.append((args, kwargs))
        return issues

    monkeypatch.setattr(reporter_site, "check_reports_tree", check)
    return calls


def test_a_problem_found_after_a_viewer_is_composed_stops_the_build(tmp_path, monkeypatch):
    env, _run, _log = _setup(tmp_path, monkeypatch, rewrite=False, added=True)
    calls = _count_checks(monkeypatch, ["page two is missing its checksum", "a second problem"])
    with pytest.raises(site_action.SiteError) as raised:
        site_action.run_site_action(env)
    assert str(raised.value) == (
        "Generated reports/ check failed: page two is missing its checksum; a second problem"
    )
    assert len(calls) == 1


def test_the_check_after_composing_names_the_caller_repository(tmp_path, monkeypatch):
    env, _run, _log = _setup(tmp_path, monkeypatch, rewrite=False, added=True)
    calls = _count_checks(monkeypatch, [])
    site_action.run_site_action(env)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[0] == tmp_path / "reports"
    assert kwargs == {"repository": OWNER}


def test_a_recomposed_expiry_page_is_checked_again_too(tmp_path, monkeypatch):
    env, _run, _log = _setup(tmp_path, monkeypatch, rewrite=True)
    calls = _count_checks(monkeypatch, ["expired page failed the tree check"])
    with pytest.raises(site_action.SiteError, match="Generated reports/ check failed"):
        site_action.run_site_action(env)
    assert len(calls) == 1


def test_a_tree_the_action_did_not_change_is_not_checked_a_second_time(tmp_path, monkeypatch):
    env, _run, _log = _setup(tmp_path, monkeypatch, rewrite=False)
    calls = _count_checks(monkeypatch, ["would fail if it were called"])
    site_action.run_site_action(env)
    assert calls == []


def test_a_run_without_a_viewer_to_compose_is_not_checked_a_second_time(tmp_path, monkeypatch):
    env, _run, _log = _setup(tmp_path, monkeypatch, rewrite=False, added=True, composed=False)
    calls = _count_checks(monkeypatch, ["would fail if it were called"])
    site_action.run_site_action(env)
    assert calls == []
