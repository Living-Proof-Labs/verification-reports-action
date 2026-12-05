# SPDX-License-Identifier: Apache-2.0
"""Publish the G1 example as the public reports index and reject fixture smoke."""

import json
import os
import re
import shutil
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

# The reporter's site index (livingproof_capability_report.site) links each scenario card to its
# latest report. The reporter in livingproof image 2.8.5 (capability-report 5.0.54) no longer
# draws a grade badge on the card, so the card link shows the G1 report is on the index.
G1_REPORT_CARD = re.compile(r'href="(?:g1/)?unitree-g1/[^"]+/latest/"')
FIXTURE_SEGMENTS = ("fixture-scenario-stock", "fixture-hallway-stock")
FIXTURE_PHRASE = "this repository's fixture"
TEXT_SUFFIXES = {".html", ".md", ".txt", ".json", ".css", ".js"}
SAMPLE_REPORT = "reports/g1/unitree-g1/stock-mujoco-hallway/latest/"
STABLE_PAGE = Path("g1/unitree-g1/stock-mujoco-hallway/latest/index.html")
RUN_ID_LINK = re.compile(r"reports/(?:[^/\s\"')<>]+/)*runs/[0-9]+/")
_LOCAL_REF = re.compile(r"""(?P<attr>\b(?:href|src))=(?P<q>["'])(?P<url>.*?)(?P=q)""")
MOCK_ROOT_FILES = ("site.json", "styles.css", "open.js")
VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi"}
_TRIALS_CELL = re.compile(
    r"<td\b[^>]*>(?:(?!</td>).)*href=(['\"])(?P<path>evidence/[^'\"]+)\1",
    re.I | re.S,
)


def _keep_public_url(url: str) -> bool:
    """Leave absolute, root-absolute, data, in-page, and already-prefixed links alone."""
    if not url or url.startswith(("#", "mailto:", "/", "g1/", "../", "index.html")):
        return True
    return urlsplit(url).scheme in {"http", "https", "data"}


def _prefix_g1_links(text: str) -> str:
    """Point the copied G1 index at the stable reports/g1/ tree."""

    def repl(match: re.Match[str]) -> str:
        url = match.group("url")
        if _keep_public_url(url):
            return match.group(0)
        quote = match.group("q")
        return f"{match.group('attr')}={quote}g1/{url}{quote}"

    return _LOCAL_REF.sub(repl, text)


def publish_public_index(reports: Path) -> None:
    """Make reports/index.html the G1 index, with scenario links under g1/."""
    source = reports / "g1" / "index.html"
    if not source.is_file():
        raise SystemExit("G1 index is missing")
    text = _prefix_g1_links(source.read_text(encoding="utf-8"))
    (reports / "index.html").write_text(text, encoding="utf-8")
    for name in MOCK_ROOT_FILES:
        leftover = reports / name
        if leftover.is_file():
            leftover.unlink()


def fixture_problems(reports: Path) -> list[str]:
    """Public fixture paths and the fixture pinned-input phrase."""
    problems: list[str] = []
    index_path = reports / "index.html"
    if index_path.is_file():
        index = index_path.read_text(encoding="utf-8")
        for name in FIXTURE_SEGMENTS:
            if name in index:
                problems.append(f"public index lists {name}")
    if not reports.is_dir():
        return problems
    for path in sorted(reports.rglob("*")):
        if path.name in FIXTURE_SEGMENTS:
            problems.append(f"public reports contain fixture path {path.relative_to(reports)}")
    for path in sorted(reports.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if FIXTURE_PHRASE in text:
            problems.append(
                f"public reports contain the fixture phrase in {path.relative_to(reports)}"
            )
    return problems


def drop_published_fixtures(reports: Path) -> None:
    """Remove fixture smoke restored from an earlier Pages artifact."""
    if not reports.is_dir():
        raise SystemExit("reports directory is missing")
    victims = [
        path for path in reports.rglob("*") if path.is_dir() and path.name in FIXTURE_SEGMENTS
    ]
    for path in sorted(victims, key=lambda item: len(item.parts), reverse=True):
        if path.exists():
            shutil.rmtree(path)
    for path in list(reports.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if FIXTURE_PHRASE in path.read_text(encoding="utf-8", errors="replace"):
            path.unlink()
    for path in sorted(
        (item for item in reports.rglob("*") if item.is_dir()),
        key=lambda item: len(item.parts),
        reverse=True,
    ):
        if path != reports and path.exists() and not any(path.iterdir()):
            path.rmdir()


def _read_run_record(path: Path) -> dict | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, TypeError):
        return None
    if not isinstance(record, dict):
        return None
    run = record.get("run") if isinstance(record.get("run"), dict) else None
    created = None if run is None else run.get("created")
    if not isinstance(created, str):
        return None
    return record


def _newest_run_folders(reports: Path) -> tuple[list[Path], list[str]]:
    """The newest readable run folder of each scenario, plus unreadable run.json paths."""
    newest: dict[Path, tuple[str, Path]] = {}
    problems: list[str] = []
    for record_path in sorted(reports.rglob("runs/*/run.json")):
        relative = record_path.relative_to(reports).as_posix()
        record = _read_run_record(record_path)
        if record is None:
            problems.append(f"{relative} is unreadable")
            continue
        created = record["run"]["created"]
        history = record_path.parent.parent
        if history not in newest or created > newest[history][0]:
            newest[history] = (created, record_path.parent)
    return [folder for _, folder in newest.values()], problems


def _ci_run_link(repository: str | None) -> re.Pattern[str]:
    # Fail closed: with no caller, no CI run href is accepted.
    if not repository:
        return re.compile(r"(?!)")
    repo = re.escape(repository)
    return re.compile(rf"""href=(["'])https://github\.com/{repo}/actions/runs/[0-9]+\1""")


def run_url_problem(relative: str, record: object, repository: str | None) -> str | None:
    """A run.json must carry a run.url that is this caller repository's own CI run page.

    The same rule as the reporter's site command, kept here because docs.yml runs this gate
    with the runner's python3, without the reporter installed.
    """
    url = None
    if isinstance(record, dict) and isinstance(record.get("run"), dict):
        url = record["run"].get("url")
    if (
        repository
        and isinstance(url, str)
        and re.fullmatch(rf"https://github\.com/{re.escape(repository)}/actions/runs/[0-9]+", url)
    ):
        return None
    if url is None:
        return f"{relative} run.url is missing"
    return f"{relative} run.url is not this repository's run"


def _has_trials_cell_link(page: str, relative: str) -> bool:
    for match in _TRIALS_CELL.finditer(page):
        if match.group("path") == relative:
            return True
    return False


# Elements whose content a browser does not render as page markup: raw text (script,
# style, xmp, …), escapable raw text (textarea, title), inert template content, and noscript
# with scripting on. A <video> inside one of them is not a player.
_INERT_ELEMENTS = frozenset(
    {
        "iframe",
        "noembed",
        "noframes",
        "noscript",
        "plaintext",
        "script",
        "style",
        "template",
        "textarea",
        "title",
        "xmp",
    }
)
_VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


class _VideoPlayers(HTMLParser):
    """Find a <video> that plays `relative`: its own first src, or, when it has no src
    attribute, the first src of a <source> that is its direct child. Paths compare exactly;
    tag and attribute names are case-insensitive, as html.parser lowercases them."""

    def __init__(self, relative: str) -> None:
        super().__init__(convert_charrefs=True)
        self.relative = relative
        self.found = False
        self._inert: list[str] = []
        self._in_video = False
        self._video_has_src = False
        self._depth = 0

    def _start(self, tag: str, attrs: list[tuple[str, str | None]], *, closed: bool) -> None:
        if self._inert:
            if tag == "template" and self._inert[-1] == "template" and not closed:
                self._inert.append(tag)
            return
        if tag in _INERT_ELEMENTS:
            if not closed:
                self._inert.append(tag)
            return
        src = next((value for name, value in attrs if name == "src"), None)
        if self._in_video:
            if tag == "source" and self._depth == 0 and not self._video_has_src:
                self.found |= src == self.relative
            elif tag not in _VOID_ELEMENTS and not closed:
                self._depth += 1
            return
        if tag == "video":
            self.found |= src == self.relative
            self._video_has_src = src is not None
            self._in_video = not closed
            self._depth = 0

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs, closed=False)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        if self._inert:
            if tag == self._inert[-1]:
                self._inert.pop()
            return
        if not self._in_video:
            return
        if tag == "video" and self._depth == 0:
            self._in_video = False
        elif self._depth and tag not in _VOID_ELEMENTS:
            self._depth -= 1


def _has_video_player(page: str, relative: str) -> bool:
    """A <video> a browser renders whose own src, or direct <source> child, is exactly the
    published path (see `_VideoPlayers`)."""
    parser = _VideoPlayers(relative)
    parser.feed(page)
    parser.close()
    return parser.found


def run_page_problems(reports: Path, repository: str | None = None) -> list[str]:
    """The newest run page of each scenario links this repo's CI run and its media.

    The allowed repository is the caller, not whatever run.url says. A missing,
    malformed or foreign run.url is a problem. Only the newest run is held to the
    link check: an older restored run was built before its page carried the links,
    and its evidence may since have been pruned. An unreadable run.json is still a
    problem. A published trial video must appear as an inline <video> player and as
    a link in the trials table.
    """
    if repository is None:
        repository = (os.environ.get("GITHUB_REPOSITORY") or "").strip() or None
    folders, problems = _newest_run_folders(reports)
    for record_path in sorted(reports.rglob("runs/*/run.json")):
        record = _read_run_record(record_path)
        if record is None:
            continue
        relative = record_path.relative_to(reports).as_posix()
        if issue := run_url_problem(relative, record, repository):
            problems.append(issue)
    for folder in folders:
        name = (folder / "index.html").relative_to(reports).as_posix()
        page_path = folder / "index.html"
        if not page_path.is_file():
            problems.append(f"{name} is missing")
            continue
        page = page_path.read_text(encoding="utf-8")
        if _ci_run_link(repository).search(page) is None:
            problems.append(f"{name} is missing the CI run link")
        evidence = folder / "evidence"
        for file in sorted(evidence.rglob("*")) if evidence.is_dir() else []:
            relative = file.relative_to(folder).as_posix()
            published_video = file.suffix.lower() in VIDEO_SUFFIXES and relative.startswith(
                "evidence/video/"
            )
            published_recording = file.suffix.lower() == ".mcap" and not file.name.endswith(
                ".robot.mcap"
            )
            if not file.is_file() or not (published_video or published_recording):
                continue
            if published_video:
                if not _has_trials_cell_link(page, relative):
                    problems.append(
                        f"{name} does not link the published {relative} in the trials table"
                    )
                if not _has_video_player(page, relative):
                    problems.append(
                        f"{name} does not include the published {relative} in the video player"
                    )
                continue
            if f"'{relative}'" not in page and f'"{relative}"' not in page:
                problems.append(f"{name} does not link the published {relative}")
    return problems


def require_published(reports: Path, g1_status: str, repository: str | None = None) -> None:
    """Fail unless the G1 site build succeeded and the public tree is the G1 example.

    A refused build can still leave index.html on disk, so file existence is not enough.
    Fixture smoke must not appear on the public index or as public run folders.
    """
    if g1_status != "success":
        raise SystemExit(f"refused site build: g1={g1_status}")
    index = (reports / "index.html").read_text(encoding="utf-8")
    if "unitree-g1" not in index or G1_REPORT_CARD.search(index) is None:
        raise SystemExit("public index is missing the G1 report")
    if problems := fixture_problems(reports):
        raise SystemExit(problems[0])
    if not (reports / STABLE_PAGE).is_file():
        raise SystemExit(f"built site is missing {SAMPLE_REPORT}")
    if problems := run_page_problems(reports, repository=repository):
        raise SystemExit(problems[0])


def require_readme_sample(site: Path, readme: Path) -> None:
    """The README sample link must be the stable latest page and exist in the built site.

    A pinned run id is not a stable sample. latest/ is the page that always
    shows the current hallway report.
    """
    text = readme.read_text(encoding="utf-8")
    if RUN_ID_LINK.search(text):
        raise SystemExit("README links a reports run id")
    if SAMPLE_REPORT not in text:
        raise SystemExit("README is missing the stable G1 report link")
    page = site / SAMPLE_REPORT / "index.html"
    if not page.is_file():
        raise SystemExit(f"built site is missing {SAMPLE_REPORT}")


def require_g1_build(reports: Path, status: str, repository: str | None = None) -> None:
    """Fail unless the pre-merge G1 site build succeeded and shows the real report."""
    if status != "success":
        raise SystemExit(f"refused site build: {status}")
    index = (reports / "index.html").read_text(encoding="utf-8")
    if "unitree-g1" not in index or G1_REPORT_CARD.search(index) is None:
        raise SystemExit("G1 site output is missing the expected report")
    if problems := run_page_problems(reports, repository=repository):
        raise SystemExit(problems[0])


def main(argv: list[str]) -> None:
    if len(argv) == 3 and argv[1] == "drop-fixtures":
        drop_published_fixtures(Path(argv[2]))
        return
    if len(argv) == 3 and argv[1] == "publish-index":
        publish_public_index(Path(argv[2]))
        return
    if len(argv) == 3 and argv[1] == "check":
        if not (os.environ.get("GITHUB_REPOSITORY") or "").strip():
            raise SystemExit("GITHUB_REPOSITORY is required")
        reports = Path(argv[2])
        require_published(reports, os.environ.get("G1_STATUS", ""))
        require_readme_sample(reports.parent, Path("README.md"))
        return
    if len(argv) == 3 and argv[1] == "g1":
        if not (os.environ.get("GITHUB_REPOSITORY") or "").strip():
            raise SystemExit("GITHUB_REPOSITORY is required")
        require_g1_build(Path(argv[2]), os.environ.get("SITE_STATUS", ""))
        return
    raise SystemExit("usage: require_reports.py drop-fixtures|publish-index|check|g1 <reports-dir>")


if __name__ == "__main__":
    main(sys.argv)
