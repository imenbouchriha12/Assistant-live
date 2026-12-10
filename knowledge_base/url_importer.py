"""Safe URL ingestion for portfolios and GitHub profiles/repositories."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx

from core.exceptions import KnowledgeBaseError

MAX_PAGE_BYTES = 2_000_000
MAX_EXTRACTED_CHARS = 60_000
MAX_README_CHARS = 30_000
_USER_AGENT = "InterviewCopilot/1.0"
_GITHUB_RESERVED = {
    "about",
    "apps",
    "collections",
    "contact",
    "enterprise",
    "explore",
    "features",
    "issues",
    "login",
    "marketplace",
    "notifications",
    "orgs",
    "pricing",
    "pulls",
    "search",
    "security",
    "settings",
    "site",
    "sponsors",
    "topics",
    "trending",
    "users",
}
_GITHUB_URL = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)"
    r"(?:/([A-Za-z0-9_.-]+))?/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_HOSTNAME = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}"
    r"(?::\d{1,5})?$"
)


def normalize_url(url: str) -> str:
    """Add https:// to bare domains such as ``example.com/page``."""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme:
        return cleaned
    candidate = "https://" + cleaned.lstrip("/")
    parsed = urlparse(candidate)
    if parsed.netloc and _HOSTNAME.match(parsed.netloc):
        return candidate
    return cleaned


@dataclass(slots=True)
class UrlContent:
    url: str
    kind: str
    title: str
    text: str


class _PageTextParser(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "template", "iframe"}
    _META_DESCRIPTIONS = {"description", "og:description", "twitter:description"}
    _BLOCK = {
        "address",
        "article",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.meta_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag == "meta":
            values = {
                str(key).lower(): (value or "") for key, value in attrs
            }
            key = (
                values.get("name")
                or values.get("property")
                or values.get("itemprop")
                or ""
            ).strip().lower()
            content = values.get("content", "").strip()
            if key in self._META_DESCRIPTIONS and content:
                self.meta_parts.append(content)
        if tag in self._SKIP:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
            return
        if tag == "title":
            self._in_title = False
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        self.parts.append(data)


def _collapse(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def detect_url_kind(url: str) -> str:
    match = _GITHUB_URL.match((url or "").strip())
    if not match:
        return "portfolio_url"
    owner = match.group(1)
    repo = match.group(2)
    if owner.casefold() in _GITHUB_RESERVED:
        return "portfolio_url"
    return "github_repo" if repo else "github_profile"


def _validate_url(url: str) -> str:
    cleaned = normalize_url(url)
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise KnowledgeBaseError("Enter a valid http(s) URL.")
    return cleaned


def _http_client(client: httpx.Client | None) -> tuple[httpx.Client, bool]:
    if client is not None:
        return client, False
    return (
        httpx.Client(
            timeout=httpx.Timeout(15.0),
            follow_redirects=True,
            max_redirects=5,
            headers={"User-Agent": _USER_AGENT},
        ),
        True,
    )


def _github_request(http: httpx.Client, path: str) -> dict | list | None:
    try:
        response = http.get(
            f"https://api.github.com{path}",
            headers={"Accept": "application/vnd.github+json"},
        )
    except httpx.HTTPError as exc:
        raise KnowledgeBaseError(f"Could not reach GitHub: {exc}") from exc
    if response.status_code == 404:
        return None
    if response.status_code in {403, 429}:
        raise KnowledgeBaseError(
            "GitHub is rate-limiting this request. Try again later or import the public page."
        )
    try:
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        raise KnowledgeBaseError(f"GitHub returned an unreadable response: {exc}") from exc
    return payload


def _github_readme(http: httpx.Client, owner: str, repo: str) -> str:
    payload = _github_request(http, f"/repos/{owner}/{repo}/readme")
    if not isinstance(payload, dict):
        return ""
    content = payload.get("content") or ""
    if not content:
        return ""
    try:
        decoded = base64.b64decode(content, validate=False).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""
    return _collapse(decoded)[:MAX_README_CHARS]


def _fetch_github(http: httpx.Client, owner: str, repo: str | None, url: str) -> UrlContent:
    if repo:
        repo = repo.removesuffix(".git")
        payload = _github_request(http, f"/repos/{owner}/{repo}")
        if not isinstance(payload, dict):
            raise KnowledgeBaseError(f"GitHub repository '{owner}/{repo}' was not found.")
        title = owner + "/" + repo
        lines = [
            f"GitHub repository: {payload.get('full_name') or title}",
            f"Description: {payload.get('description') or 'No description'}",
            f"Primary language: {payload.get('language') or 'Unknown'}",
        ]
        topics = payload.get("topics") or []
        if topics:
            lines.append("Topics: " + ", ".join(map(str, topics)))
        lines.append(
            "Stars: {stars} · Forks: {forks} · Open issues: {issues}".format(
                stars=payload.get("stargazers_count", 0),
                forks=payload.get("forks_count", 0),
                issues=payload.get("open_issues_count", 0),
            )
        )
        if payload.get("homepage"):
            lines.append(f"Homepage: {payload['homepage']}")
        readme = _github_readme(http, owner, repo)
        if readme:
            lines.append(f"\nREADME:\n{readme}")
        return UrlContent(url=url, kind="github_repo", title=title, text="\n".join(lines))

    payload = _github_request(http, f"/users/{owner}")
    if not isinstance(payload, dict):
        raise KnowledgeBaseError(f"GitHub profile '{owner}' was not found.")
    title = payload.get("name") or payload.get("login") or owner
    lines = [
        f"GitHub profile: {title} (@{payload.get('login') or owner})",
        f"Bio: {payload.get('bio') or 'No bio'}",
        f"Company: {payload.get('company') or '—'}",
        f"Location: {payload.get('location') or '—'}",
        f"Website: {payload.get('blog') or '—'}",
        f"Public repositories: {payload.get('public_repos', 0)}",
        f"Followers: {payload.get('followers', 0)}",
    ]
    repos = _github_request(http, f"/users/{owner}/repos?per_page=6&sort=updated")
    if isinstance(repos, list) and repos:
        lines.append("\nRecent repositories:")
        for item in repos:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or "repository"
            description = item.get("description") or ""
            language = item.get("language") or ""
            stars = item.get("stargazers_count", 0)
            detail = " · ".join(part for part in (language, f"★ {stars}") if part)
            lines.append(f"- {name}: {description} ({detail})" if detail else f"- {name}: {description}")
    return UrlContent(
        url=url,
        kind="github_profile",
        title=title,
        text="\n".join(lines)[:MAX_EXTRACTED_CHARS],
    )


def _fetch_page(http: httpx.Client, url: str) -> UrlContent:
    try:
        response = http.get(url)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise KnowledgeBaseError(
            f"The page returned HTTP {exc.response.status_code}: {url}"
        ) from exc
    except httpx.HTTPError as exc:
        raise KnowledgeBaseError(f"Could not fetch {url}: {exc}") from exc

    content_type = response.headers.get("content-type", "").casefold()
    if content_type and not any(
        marker in content_type for marker in ("text/html", "text/plain", "application/xhtml")
    ):
        raise KnowledgeBaseError("Only web pages and text pages can be imported from a URL.")
    raw = response.content[:MAX_PAGE_BYTES]
    try:
        html = raw.decode(response.encoding or "utf-8", errors="replace")
    except (LookupError, UnicodeError):
        html = raw.decode("utf-8", errors="replace")

    parser = _PageTextParser()
    try:
        parser.feed(html)
    except Exception as exc:  # noqa: BLE001 - malformed HTML should not crash imports
        raise KnowledgeBaseError(f"Could not read the page content: {exc}") from exc
    page_title = _collapse(" ".join(parser.title_parts)) or urlparse(url).netloc
    body_text = _collapse("".join(parser.parts))
    seen: set[str] = set()
    descriptions: list[str] = []
    for raw in parser.meta_parts:
        item = _collapse(raw)
        key = item.casefold()
        if not item or key in seen or key in body_text.casefold():
            continue
        seen.add(key)
        descriptions.append(item)
    parts = [body_text] if body_text else []
    description_text = "\n\n".join(descriptions)
    if description_text:
        if not body_text:
            parts.append(f"{page_title}\n\n{description_text}")
        else:
            parts.append(description_text)
    text = _collapse("\n\n".join(parts))[:MAX_EXTRACTED_CHARS]
    if len(text) < 40:
        raise KnowledgeBaseError("No readable text was found on this page.")
    return UrlContent(
        url=url,
        kind="portfolio_url",
        title=page_title[:160],
        text=text,
    )


def fetch_url(url: str, client: httpx.Client | None = None) -> UrlContent:
    """Fetch and extract readable content from a public URL."""
    cleaned = _validate_url(url)
    kind = detect_url_kind(cleaned)
    http, owns = _http_client(client)
    try:
        if kind in {"github_profile", "github_repo"}:
            match = _GITHUB_URL.match(cleaned)
            if match:
                return _fetch_github(http, match.group(1), match.group(2), cleaned)
        return _fetch_page(http, cleaned)
    except KnowledgeBaseError:
        raise
    except httpx.HTTPError as exc:
        raise KnowledgeBaseError(f"Could not fetch the URL: {exc}") from exc
    finally:
        if owns:
            http.close()
