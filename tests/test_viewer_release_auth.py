# SPDX-License-Identifier: Apache-2.0
"""#92: the viewer-release lookups send the workflow token to api.github.com and nowhere else.

api.github.com allows 60 unauthenticated calls an hour per address. With a token the
lookups use the token's own limit. Without one, behaviour is as before. The token goes on
the three API reads (release, tag ref, tag object) and never on the asset download, a
redirect, another host, or a non-HTTPS URL.
"""

import hashlib
import json
from urllib.request import Request

import pytest

import trusted_viewer
import viewer_release
from viewer_release import ReleaseRedirects, fetch_release_viewer

TOKEN = "ghs_unit_test_token"
RAW = b"<html>owned code</html>"
API = "https://api.github.com/repos/Example/viewer"
ASSET_URL = "https://github.com/Example/viewer/releases/download/v1.2.3/viewer.html"
PIN = dict(
    viewer_repository="Example/viewer",
    viewer_tag="v1.2.3",
    viewer_commit="a" * 40,
    viewer_asset="viewer.html",
    viewer_sha256=hashlib.sha256(RAW).hexdigest(),
)


def _responses(commit="a" * 40, tag_object=False):
    asset = dict(
        name="viewer.html", state="uploaded", size=len(RAW), browser_download_url=ASSET_URL
    )
    release = dict(
        tag_name="v1.2.3", draft=False, prerelease=False, published_at="2026-01-01", assets=[asset]
    )
    ref = {"object": {"type": "tag", "sha": "t" * 40}} if tag_object else None
    return {
        f"{API}/releases/tags/v1.2.3": json.dumps(release).encode(),
        f"{API}/git/ref/tags/v1.2.3": json.dumps(
            ref or {"object": {"type": "commit", "sha": commit}}
        ).encode(),
        f"{API}/git/tags/{'t' * 40}": json.dumps(
            {"object": {"type": "commit", "sha": commit}}
        ).encode(),
        ASSET_URL: RAW,
    }


class _Response:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=-1):
        return self.raw[:limit] if limit >= 0 else self.raw


class _Opener:
    """Stands in for the urllib opener and records the Authorization each request carries."""

    def __init__(self, responses, seen):
        self.responses = responses
        self.seen = seen

    def open(self, request, timeout=None):
        self.seen.append((request.full_url, request.get_header("Authorization")))
        return _Response(self.responses[request.full_url])


@pytest.fixture
def network(monkeypatch):
    seen = []

    def install(responses):
        monkeypatch.setattr(
            viewer_release, "build_opener", lambda *handlers: _Opener(responses, seen)
        )
        return seen

    return install


@pytest.mark.parametrize("tag_object", [False, True])
def test_the_token_goes_on_every_api_call_and_on_nothing_else(network, tag_object):
    seen = network(_responses(tag_object=tag_object))
    assert fetch_release_viewer(PIN, token=TOKEN) == RAW
    api_calls = [call for call in seen if call[0].startswith("https://api.github.com/")]
    assert len(api_calls) == (3 if tag_object else 2)
    assert all(auth == f"Bearer {TOKEN}" for _, auth in api_calls)
    assert [auth for url, auth in seen if not url.startswith("https://api.github.com/")] == [None]
    assert (ASSET_URL, None) in seen


def test_without_a_token_nothing_is_authenticated(network):
    seen = network(_responses())
    assert fetch_release_viewer(PIN) == RAW
    assert fetch_release_viewer(PIN, token=None) == RAW
    assert fetch_release_viewer(PIN, token="") == RAW
    assert seen and all(auth is None for _, auth in seen)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/Example/viewer/releases/download/v1.2.3/viewer.html",
        "https://release-assets.githubusercontent.com/github-production-release-asset/1",
        "https://api.github.com.example.invalid/repos/Example/viewer",
        "https://example.invalid/api.github.com/repos/Example/viewer",
        "https://uploads.github.com/repos/Example/viewer",
        "https://user@api.github.com/repos/Example/viewer",
        "http://api.github.com/repos/Example/viewer",
        "https://API.GITHUB.COM.evil/repos/Example/viewer",
    ],
)
def test_the_header_is_only_for_https_api_github_com(url):
    assert viewer_release.release_request(url, TOKEN).get_header("Authorization") is None


@pytest.mark.parametrize(
    "url",
    [
        "https://api.github.com/repos/Example/viewer/releases/tags/v1.2.3",
        "https://API.github.com/repos/Example/viewer/git/ref/tags/v1.2.3",
    ],
)
def test_the_header_is_set_for_api_github_com(url):
    request = viewer_release.release_request(url, TOKEN)
    assert request.get_header("Authorization") == f"Bearer {TOKEN}"
    assert request.get_header("Accept") == "application/vnd.github+json"


@pytest.mark.parametrize(
    "target",
    [
        "https://github.com/Example/viewer/releases/download/v1.2.3/viewer.html",
        "https://release-assets.githubusercontent.com/github-production-release-asset/1",
    ],
)
def test_a_redirect_never_carries_the_token(target):
    request = viewer_release.release_request(f"{API}/releases/tags/v1.2.3", TOKEN)
    assert request.get_header("Authorization") == f"Bearer {TOKEN}"
    followed = ReleaseRedirects().redirect_request(request, None, 302, "Found", {}, target)
    assert isinstance(followed, Request)
    assert followed.get_header("Authorization") is None
    assert followed.full_url == target


def test_the_injected_reader_is_still_used_as_given():
    calls = []

    def read(request):
        calls.append(request)
        return _responses()[request]

    assert fetch_release_viewer(PIN, read, token=TOKEN) == RAW
    assert calls[0] == f"{API}/releases/tags/v1.2.3"


def _entry_file(tmp_path):
    entry = {
        "recording_format": "mcap",
        "evaluator": {"id": "viewer", "publisher": "Example", "kind": "advisory", "version": "1"},
        "approved_trials": [
            {
                "run_id": "1",
                "configuration": "stock",
                "index": 1,
                "observation_sha256": "a" * 64,
            }
        ],
        **PIN,
    }
    path = tmp_path / "viewers.json"
    path.write_text(json.dumps([entry]), encoding="utf-8")
    return path


def test_load_viewers_hands_the_token_to_the_release_fetch(tmp_path, monkeypatch):
    calls = []

    def fake(entry, **kwargs):
        calls.append(kwargs)
        return RAW

    monkeypatch.setattr(viewer_release, "fetch_release_viewer", fake)
    path = _entry_file(tmp_path)
    trusted_viewer.load_viewers(path, historical=True, token=TOKEN)
    trusted_viewer.load_viewers(path, historical=True)
    trusted_viewer.load_history_viewers(path, token=TOKEN)
    assert [call.get("token") for call in calls] == [TOKEN, None, TOKEN]


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"GITHUB_TOKEN": "from-github-token"}, "from-github-token"),
        ({"INPUT_GITHUB_TOKEN": "from-input"}, "from-input"),
        ({"INPUT_GITHUB_TOKEN": "from-input", "GITHUB_TOKEN": "other"}, "from-input"),
        ({"INPUT_GITHUB_TOKEN": "  "}, None),
        ({}, None),
    ],
)
def test_the_site_step_passes_its_token_to_the_viewer_lookups(tmp_path, monkeypatch, env, expected):
    import site_action
    from test_site_action_site_command import _env, _fake_reporter

    seen = []

    def fake(entry, **kwargs):
        seen.append(kwargs.get("token"))
        return RAW

    monkeypatch.setattr(viewer_release, "fetch_release_viewer", fake)
    monkeypatch.setattr(trusted_viewer, "validate_history", lambda *args, **kwargs: None)
    bin_dir, _ = _fake_reporter(tmp_path)
    (tmp_path / "runs").mkdir()
    base = _env(tmp_path, bin_dir, INPUT_HISTORICAL_VIEWERS=str(_entry_file(tmp_path)))
    site_action.run_site_action({**base, **env})
    assert seen == [expected]
