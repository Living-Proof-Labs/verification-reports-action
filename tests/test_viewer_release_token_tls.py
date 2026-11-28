# SPDX-License-Identifier: Apache-2.0
"""#92 over real TLS: the token reaches api.github.com and no other request.

tests/test_viewer_release_auth.py drives the lookups through a recording opener. These tests
use the real urllib opener and redirect handler against a local TLS server that stands in for
every host (the name resolves to it, the certificate names each host), so what urllib does
with headers on a redirect, with a look-alike name or with userinfo is observed on the wire.
"""

import hashlib
import json
import shutil
import socket
import ssl
import subprocess
import threading
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import viewer_release
from trusted_viewer import SiteError

TOKEN = "wire-test-token-0123456789"
HOSTS = [
    "api.github.com",
    "github.com",
    "uploads.github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "api.github.com.evil.com",
    "evilapi.github.com",
    "evil.com",
]
RAW = b"<html>viewer</html>"
REPO = "Example/viewer"
ASSET_PATH = f"/{REPO}/releases/download/v1.2.3/viewer.html"
PIN = dict(
    viewer_repository=REPO,
    viewer_tag="v1.2.3",
    viewer_commit="a" * 40,
    viewer_asset="viewer.html",
    viewer_sha256=hashlib.sha256(RAW).hexdigest(),
)

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs the openssl CLI")


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    folder = tmp_path_factory.mktemp("tls")
    names = ",".join(f"DNS:{host}" for host in HOSTS)
    subprocess.run(
        [
            *(
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
            ),
            *("-nodes", "-days", "1"),
            *("-subj", "/CN=api.github.com", "-addext", f"subjectAltName={names}"),
            *("-keyout", str(folder / "key.pem"), "-out", str(folder / "cert.pem")),
        ],
        check=True,
        capture_output=True,
    )
    return folder / "cert.pem", folder / "key.pem"


class Wire:
    """A TLS server that records each request's host, path and Authorization header."""

    def __init__(self, certificate):
        self.requests = []
        self.routes = {}
        wire = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                host = (self.headers.get("Host") or "").split(":")[0].lower()
                wire.requests.append(
                    dict(host=host, path=self.path, auth=self.headers.get("Authorization"))
                )
                status, headers, body = wire.routes.get((host, self.path), (200, {}, b"ok"))
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*map(str, certificate))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.02), daemon=True
        ).start()

    def seen(self, host):
        return [r for r in self.requests if r["host"] == host]


@pytest.fixture
def wire(certificate, monkeypatch):
    server = Wire(certificate)
    client = ssl.create_default_context(cafile=str(certificate[0]))
    real = socket.create_connection
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda address, *a, **k: real(("127.0.0.1", server.port), *a, **k),
    )
    monkeypatch.setattr(
        viewer_release, "HTTPSHandler", lambda: urllib.request.HTTPSHandler(context=client)
    )
    yield server
    server.server.shutdown()
    server.server.server_close()


def test_the_token_is_sent_to_api_github_com_over_tls(wire):
    assert viewer_release.read_url("https://api.github.com/ok", TOKEN) == b"ok"
    assert wire.requests == [dict(host="api.github.com", path="/ok", auth=f"Bearer {TOKEN}")]


def test_no_token_means_no_authorization_header_on_the_wire(wire):
    viewer_release.read_url("https://api.github.com/ok")
    viewer_release.read_url("https://api.github.com/ok", None)
    viewer_release.read_url("https://api.github.com/ok", "")
    assert [r["auth"] for r in wire.requests] == [None, None, None]


@pytest.mark.parametrize("host", [h for h in HOSTS if h != "api.github.com"])
def test_another_host_never_receives_the_token(wire, host):
    viewer_release.read_url(f"https://{host}/ok", TOKEN)
    assert wire.requests and all(r["auth"] is None for r in wire.requests)
    assert all(r["host"] == host for r in wire.requests)


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com@api.github.com/ok",
        "https://user:pw@api.github.com/ok",
        "https://:@api.github.com/ok",
        "https://api.github.com@evil.com/ok",
        "https://api.github.com:8443/ok",
        "https://api.github.com./ok",
        "https://\u0430pi.github.com/ok",
        "https://xn--pi-7cd.github.com/ok",
        "https://api\u3002github\u3002com/ok",
        "https://api.github.com%2eevil.com/ok",
        "http://api.github.com/ok",
    ],
)
def test_a_look_alike_or_userinfo_form_is_sent_without_the_token(wire, url):
    try:
        viewer_release.read_url(url, TOKEN)
    except Exception as error:  # a form that cannot connect has sent nothing, which is also safe
        assert TOKEN not in _rendered(error)
    assert all(r["auth"] is None for r in wire.requests)


@pytest.mark.parametrize("url", ["HTTPS://API.GITHUB.COM/ok", "https://api.github.com:443/ok"])
def test_the_same_host_in_another_spelling_is_still_api_github_com(wire, url):
    viewer_release.read_url(url, TOKEN)
    assert [r["auth"] for r in wire.requests] == [f"Bearer {TOKEN}"]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("target", ["github.com", "release-assets.githubusercontent.com"])
def test_a_redirect_from_api_github_com_to_a_download_host_drops_the_token(wire, status, target):
    wire.routes[("api.github.com", "/go")] = (status, {"Location": f"https://{target}/file"}, b"")
    assert viewer_release.read_url("https://api.github.com/go", TOKEN) == b"ok"
    assert [(r["host"], r["auth"]) for r in wire.requests] == [
        ("api.github.com", f"Bearer {TOKEN}"),
        (target, None),
    ]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(
    "location",
    [
        "https://objects.githubusercontent.com/file",
        "https://uploads.github.com/file",
        "https://evil.com/file",
        "https://api.github.com.evil.com/file",
        "https://evilapi.github.com/file",
        "https://api.github.com/other",
        "http://github.com/file",
        "https://user@github.com/file",
    ],
)
def test_a_redirect_to_any_other_target_is_refused_and_never_requested(wire, status, location):
    wire.routes[("api.github.com", "/go")] = (status, {"Location": location}, b"")
    with pytest.raises(SiteError, match="trusted GitHub download host"):
        viewer_release.read_url("https://api.github.com/go", TOKEN)
    assert [r["host"] for r in wire.requests] == ["api.github.com"]


def _release_routes(wire, tag_object=False, redirect=True):
    api = f"/repos/{REPO}"
    asset = dict(
        name="viewer.html",
        state="uploaded",
        size=len(RAW),
        browser_download_url=f"https://github.com{ASSET_PATH}",
    )
    release = dict(
        tag_name="v1.2.3", draft=False, prerelease=False, published_at="2026-01-01", assets=[asset]
    )
    ref = {"object": {"type": "tag", "sha": "t" * 40} if tag_object else None}
    ref["object"] = ref["object"] or {"type": "commit", "sha": "a" * 40}
    wire.routes[("api.github.com", f"{api}/releases/tags/v1.2.3")] = (
        200,
        {},
        json.dumps(release).encode(),
    )
    wire.routes[("api.github.com", f"{api}/git/ref/tags/v1.2.3")] = (
        200,
        {},
        json.dumps(ref).encode(),
    )
    wire.routes[("api.github.com", f"{api}/git/tags/{'t' * 40}")] = (
        200,
        {},
        json.dumps({"object": {"type": "commit", "sha": "a" * 40}}).encode(),
    )
    if redirect:
        wire.routes[("github.com", ASSET_PATH)] = (
            302,
            {"Location": "https://release-assets.githubusercontent.com/blob"},
            b"",
        )
        wire.routes[("release-assets.githubusercontent.com", "/blob")] = (200, {}, RAW)
    else:
        wire.routes[("github.com", ASSET_PATH)] = (200, {}, RAW)


@pytest.mark.parametrize("tag_object", [False, True])
@pytest.mark.parametrize("redirect", [False, True])
def test_the_whole_lookup_sends_the_token_on_the_api_reads_and_nowhere_else(
    wire, tag_object, redirect
):
    _release_routes(wire, tag_object, redirect)
    assert viewer_release.fetch_release_viewer(PIN, token=TOKEN) == RAW
    api = wire.seen("api.github.com")
    assert api and all(r["auth"] == f"Bearer {TOKEN}" for r in api)
    others = [r for r in wire.requests if r["host"] != "api.github.com"]
    assert [r["host"] for r in others][0] == "github.com"
    assert others and all(r["auth"] is None for r in others)
    assert len(api) == (3 if tag_object else 2)


@pytest.mark.parametrize("token", [None, ""])
def test_the_whole_lookup_without_a_token_sends_no_authorization_at_all(wire, token):
    _release_routes(wire)
    assert viewer_release.fetch_release_viewer(PIN, token=token) == RAW
    assert wire.requests and all(r["auth"] is None for r in wire.requests)


def _rendered(error):
    seen, text = set(), []
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        text += [str(error), repr(error), "".join(traceback.format_exception(error))]
        error = error.__cause__ or error.__context__
    return "\n".join(text)


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_an_api_error_does_not_show_the_token(wire, status):
    _release_routes(wire)
    wire.routes[("api.github.com", f"/repos/{REPO}/releases/tags/v1.2.3")] = (status, {}, b"no")
    with pytest.raises(urllib.error.HTTPError) as raised:
        viewer_release.fetch_release_viewer(PIN, token=TOKEN)
    assert TOKEN not in _rendered(raised.value)
    assert TOKEN not in str(raised.value.headers)


def test_a_refused_redirect_and_a_bad_body_do_not_show_the_token(wire):
    _release_routes(wire)
    release = ("api.github.com", f"/repos/{REPO}/releases/tags/v1.2.3")
    wire.routes[release] = (302, {"Location": "https://evil.com/x"}, b"")
    with pytest.raises(SiteError) as refused:
        viewer_release.fetch_release_viewer(PIN, token=TOKEN)
    wire.routes[release] = (200, {}, b"not json")
    with pytest.raises(ValueError) as bad:
        viewer_release.fetch_release_viewer(PIN, token=TOKEN)
    assert TOKEN not in _rendered(refused.value) + _rendered(bad.value)


def test_a_connection_failure_does_not_show_the_token(wire, monkeypatch):
    def refuse(*args, **kwargs):
        raise ConnectionRefusedError(111, "Connection refused")

    monkeypatch.setattr(socket, "create_connection", refuse)
    with pytest.raises(OSError) as raised:
        viewer_release.fetch_release_viewer(PIN, token=TOKEN)
    assert TOKEN not in _rendered(raised.value)
