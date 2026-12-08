"""Unified GitLab client setup, adaptive rate-limit retries, REST pagination, and GraphQL queries."""

from __future__ import annotations

import os
import random
import threading
import time
from typing import Any, Iterator

import gitlab
import requests
from requests.adapters import HTTPAdapter

RETRYABLE_EXCEPTIONS = (gitlab.exceptions.GitlabError, requests.exceptions.RequestException)
NON_RETRYABLE_STATUS_CODES = frozenset({400, 401, 403, 404, 405, 409, 410, 422})

DEFAULT_GROUP = os.environ.get("GITLAB_GROUP", "audacy-inc")


def is_retryable_exception(exc: BaseException) -> bool:
    """Return True only for transient network, 429 rate-limit, or 5xx server errors."""
    if isinstance(exc, gitlab.exceptions.GitlabAuthenticationError):
        return False
    code = getattr(exc, "response_code", None)
    if code is None and isinstance(exc, requests.HTTPError) and exc.response is not None:
        code = exc.response.status_code
    if code in NON_RETRYABLE_STATUS_CODES:
        return False
    if code is not None:
        return code == 429 or code >= 500
    return isinstance(exc, RETRYABLE_EXCEPTIONS)


def _retry_delay(exc: BaseException, attempt: int, backoff: float) -> float:
    """Compute retry delay respecting Retry-After header when present, plus jitter."""
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) or getattr(exc, "headers", None) or {}
    retry_after = headers.get("Retry-After") or headers.get("retry-after")
    if retry_after:
        try:
            return min(float(retry_after), 60.0) + random.uniform(0.05, 0.35)
        except ValueError:
            pass
    base = backoff * (2 ** attempt)
    return min(base, 45.0) + random.uniform(0.05, 0.5)


def get_gitlab_client(pool_maxsize: int = 24) -> gitlab.Gitlab:
    """Build an authenticated python-gitlab client with connection pooling.

    Requires GITLAB_TOKEN. GITLAB_URL defaults to https://gitlab.com.
    """
    url = os.environ.get("GITLAB_URL", "https://gitlab.com")
    token = os.environ.get("GITLAB_TOKEN")

    if not token:
        raise RuntimeError(
            "GITLAB_TOKEN is not set. Add it to your .env file "
            "(see .env.example)."
        )

    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_maxsize, pool_maxsize=pool_maxsize)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    verify = os.environ.get("REQUESTS_CA_BUNDLE") or True
    return gitlab.Gitlab(url=url, private_token=token, session=session, ssl_verify=verify, per_page=100)


def test_connection() -> bool:
    """Authenticate against GitLab and print the resulting user identity."""
    print("Testing GitLab connection...")
    gl = get_gitlab_client()

    try:
        gl.auth()
    except gitlab.exceptions.GitlabAuthenticationError as exc:
        print(f"Authentication failed: {exc}")
        return False
    except gitlab.exceptions.GitlabError as exc:
        print(f"Could not reach GitLab: {exc}")
        return False

    user = gl.user
    print("Connected to GitLab successfully.")
    print(f"  URL:      {gl.url}")
    print(f"  User:     {user.username} ({user.name})")
    print(f"  User ID:  {user.id}")
    return True


def _call_with_retries(fn, *args, retries: int = 3, backoff: float = 1.5, **kwargs):
    """Retry a GitLab API call on transient network/429/5xx errors without retrying 401/403/404."""
    last_exc = None
    for attempt in range(retries):
        try:
            return fn(*args, **kwargs)
        except RETRYABLE_EXCEPTIONS as exc:
            if not is_retryable_exception(exc) or attempt >= retries - 1:
                raise
            last_exc = exc
            time.sleep(_retry_delay(exc, attempt, backoff))
    raise last_exc  # pragma: no cover


def get_group(gl: gitlab.Gitlab, group_path: str = DEFAULT_GROUP):
    """Fetch the group object once, shared by project listing and group-level runners."""
    return _call_with_retries(gl.groups.get, group_path.strip("/"))


def list_group_projects(gl: gitlab.Gitlab, group, archived: bool = False):
    """Return all active (non-archived) projects under a group, including subgroups."""
    print(f"Listing projects under group '{group.full_path}' (archived={archived})...")
    return _call_with_retries(
        group.projects.list, all=True, include_subgroups=True, archived=archived
    )


class SharedGitLabSession:
    """Thread-safe pooled HTTP client for REST v4 + GraphQL with adaptive rate-limit pacing."""

    def __init__(
        self,
        url: str | None = None,
        token: str | None = None,
        verify: bool | str | None = None,
        timeout: int = 30,
        pool_maxsize: int = 24,
    ):
        resolved_url = (url or os.environ.get("GITLAB_URL", "https://gitlab.com")).rstrip("/")
        resolved_token = token or os.environ.get("GITLAB_TOKEN")
        if not resolved_token:
            raise RuntimeError("GITLAB_TOKEN is not set.")
        self.root_url = resolved_url
        self.base_v4 = f"{resolved_url}/api/v4"
        self.graphql_url = f"{resolved_url}/api/graphql"
        self.timeout = timeout
        self._lock = threading.Lock()
        self._pause_until = 0.0

        self.session = requests.Session()
        adapter = HTTPAdapter(pool_connections=pool_maxsize, pool_maxsize=pool_maxsize)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({
            "PRIVATE-TOKEN": resolved_token,
            "Authorization": f"Bearer {resolved_token}",
            "User-Agent": "gitlab-health-dashboard/2.0",
        })
        self.session.verify = verify if verify is not None else (os.environ.get("REQUESTS_CA_BUNDLE") or True)

    def _pace(self) -> None:
        with self._lock:
            wait = self._pause_until - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _observe_headers(self, headers: Any) -> None:
        remaining = headers.get("RateLimit-Remaining")
        if remaining is not None:
            try:
                rem = int(remaining)
                if rem < 25:
                    with self._lock:
                        self._pause_until = max(self._pause_until, time.monotonic() + 1.0)
            except ValueError:
                pass

    def request(self, method: str, path_or_url: str, *, params: dict | None = None, json_body: dict | None = None) -> requests.Response | None:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_v4}{path_or_url}"
        for attempt in range(5):
            self._pace()
            try:
                resp = self.session.request(method, url, params=params, json=json_body, timeout=self.timeout)
            except requests.RequestException:
                if attempt >= 4:
                    raise
                time.sleep(min(1.5 * (2 ** attempt), 30.0) + random.uniform(0.05, 0.4))
                continue

            self._observe_headers(resp.headers)
            if resp.status_code == 404:
                return None
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt >= 4:
                    resp.raise_for_status()
                retry_after = resp.headers.get("Retry-After")
                delay = min(float(retry_after), 60.0) if retry_after and retry_after.isdigit() else min(1.5 * (2 ** attempt), 45.0)
                with self._lock:
                    self._pause_until = max(self._pause_until, time.monotonic() + delay)
                time.sleep(delay + random.uniform(0.05, 0.4))
                continue
            resp.raise_for_status()
            return resp
        return None  # pragma: no cover

    def get_json(self, path: str, params: dict | None = None) -> Any:
        resp = self.request("GET", path, params=params)
        return None if resp is None else resp.json()

    def get_text(self, path: str, params: dict | None = None) -> str | None:
        resp = self.request("GET", path, params=params)
        return None if resp is None else resp.text

    def paginate(self, path: str, params: dict | None = None, limit: int | None = None) -> Iterator[dict]:
        q = dict(params or {})
        q.setdefault("per_page", 100)
        if q.get("order_by") == "id":
            q.setdefault("pagination", "keyset")
        q = {k: v for k, v in q.items() if v is not None}
        url: str | None = path
        count = 0
        while url:
            resp = self.request("GET", url, params=q)
            if resp is None:
                return
            data = resp.json()
            if not data:
                return
            for item in data:
                yield item
                count += 1
                if limit and count >= limit:
                    return
            nxt = resp.links.get("next", {}).get("url")
            if nxt:
                url, q = nxt, None
            else:
                next_page = resp.headers.get("X-Next-Page") or resp.headers.get("x-next-page")
                if next_page:
                    q = dict(q or {}, page=next_page)
                else:
                    url = None

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        resp = self.request("POST", self.graphql_url, json_body={"query": query, "variables": variables or {}})
        if resp is None:
            return {}
        payload = resp.json()
        if payload.get("errors"):
            msgs = "; ".join(e.get("message", str(e)) for e in payload["errors"])
            raise RuntimeError(f"GitLab GraphQL error: {msgs}")
        return payload.get("data") or {}
