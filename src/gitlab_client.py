"""Small, dependency-free client for the GitLab REST API.

The client intentionally exposes a generic :meth:`request` method in addition to
the convenience ``get`` and pagination helpers.  This keeps the collectors easy
to test and makes the module useful for endpoints not yet modelled by the
project.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlparse, urlunparse
from urllib.request import Request, build_opener

JsonValue = dict[str, Any] | list[Any] | str | int | float | bool | None


class GitLabClientError(RuntimeError):
    """Base exception raised for GitLab client failures."""


class GitLabConnectionError(GitLabClientError):
    """Raised when GitLab could not be reached."""


class GitLabResponseError(GitLabClientError):
    """Raised when GitLab returns a response that cannot be decoded."""


class GitLabHTTPError(GitLabClientError):
    """A non-successful HTTP response from GitLab."""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        method: str,
        url: str,
        payload: JsonValue = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.method = method
        self.url = url
        self.payload = payload
        super().__init__(f"GitLab API {method} {url} returned {status_code}: {message}")


class _ResponseLike(Protocol):
    headers: Any

    def read(self) -> bytes: ...

    def getcode(self) -> int: ...


class _OpenerLike(Protocol):
    def open(self, request: Request, *, timeout: float) -> _ResponseLike: ...


Transport = Callable[..., _ResponseLike] | _OpenerLike


@dataclass(frozen=True, slots=True)
class GitLabResponse:
    """Decoded API response and the HTTP metadata used for pagination."""

    data: JsonValue
    status_code: int
    headers: Mapping[str, str]
    url: str


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.casefold()
    for key, value in headers.items():
        if str(key).casefold() == wanted:
            return str(value)
    return None


def _json_error_message(payload: JsonValue, fallback: str) -> str:
    if isinstance(payload, dict):
        message = payload.get("message", payload.get("error", fallback))
        if isinstance(message, str):
            return message
        if message is not None:
            return json.dumps(message, ensure_ascii=False, sort_keys=True)
    if isinstance(payload, str) and payload.strip():
        return payload.strip()
    return fallback


class GitLabClient:
    """A robust GitLab v4 REST client based on :mod:`urllib`.

    ``base_url`` may be either the GitLab root URL (``https://gitlab.com``) or
    the full API URL (``https://gitlab.com/api/v4``).  ``opener``/``transport``
    can be an object with an ``open`` method or a callable accepting a
    :class:`urllib.request.Request`; this is useful for deterministic offline
    tests.
    """

    DEFAULT_PER_PAGE = 100

    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        *,
        auth_type: str = "private-token",
        timeout: float = 30.0,
        per_page: int = DEFAULT_PER_PAGE,
        opener: Transport | None = None,
        transport: Transport | None = None,
        user_agent: str = "gitlab-platform-analytics/1.0",
    ) -> None:
        if opener is not None and transport is not None:
            raise ValueError("Pass either opener or transport, not both")
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if not 1 <= per_page <= 100:
            raise ValueError("per_page must be between 1 and 100")

        parsed = urlparse(base_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parsed.query or parsed.fragment:
            raise ValueError("base_url must not contain a query string or fragment")

        path = parsed.path.rstrip("/")
        if not re.search(r"/api/v\d+$", path, flags=re.IGNORECASE):
            path = f"{path}/api/v4" if path else "/api/v4"
        self.base_url = urlunparse((parsed.scheme.lower(), parsed.netloc, path, "", "", "")).rstrip(
            "/"
        )
        self.token = token.strip() if token else None
        self.auth_type = self._normalise_auth_type(auth_type)
        self.timeout = float(timeout)
        self.per_page = per_page
        self.user_agent = user_agent
        self._transport = transport or opener or build_opener()

    @staticmethod
    def _normalise_auth_type(auth_type: str) -> str:
        normalised = auth_type.strip().lower().replace("_", "-")
        aliases = {
            "private": "private-token",
            "private-token": "private-token",
            "token": "private-token",
            "bearer": "bearer",
            "oauth": "bearer",
        }
        try:
            return aliases[normalised]
        except KeyError as exc:
            raise ValueError("auth_type must be 'private-token' or 'bearer'") from exc

    @staticmethod
    def encode_path_segment(value: str | int) -> str:
        """Encode an ID or namespaced GitLab path for one URL path segment."""

        return quote(str(value), safe="")

    @classmethod
    def project_endpoint(cls, project_id: str | int, suffix: str = "") -> str:
        endpoint = f"projects/{cls.encode_path_segment(project_id)}"
        return f"{endpoint}/{suffix.lstrip('/')}" if suffix else endpoint

    def _auth_headers(self) -> dict[str, str]:
        if not self.token:
            return {}
        if self.auth_type == "bearer":
            return {"Authorization": f"Bearer {self.token}"}
        return {"PRIVATE-TOKEN": self.token}

    @staticmethod
    def _query_pairs(params: Mapping[str, Any] | None) -> list[tuple[str, Any]]:
        pairs: list[tuple[str, Any]] = []
        for key, value in (params or {}).items():
            if value is None:
                continue
            values: Iterable[Any] = (
                value if isinstance(value, (list, tuple, set, frozenset)) else (value,)
            )
            for item in values:
                if item is None:
                    continue
                if isinstance(item, bool):
                    item = str(item).lower()
                pairs.append((str(key), item))
        return pairs

    def build_url(self, path: str, params: Mapping[str, Any] | None = None) -> str:
        """Build an API URL, preserving existing query parameters."""

        parsed = urlparse(path)
        if parsed.scheme or parsed.netloc:
            if (parsed.scheme.lower(), parsed.netloc.casefold()) != (
                urlparse(self.base_url).scheme,
                urlparse(self.base_url).netloc.casefold(),
            ):
                raise ValueError("absolute API URLs must use the configured GitLab origin")
            url = path
        else:
            url = urljoin(f"{self.base_url}/", path.lstrip("/"))

        parsed_url = urlparse(url)
        query = parse_qsl(parsed_url.query, keep_blank_values=True)
        query.extend(self._query_pairs(params))
        return urlunparse(parsed_url._replace(query=urlencode(query, doseq=True)))

    def _open(self, request: Request) -> _ResponseLike:
        if hasattr(self._transport, "open"):
            return self._transport.open(request, timeout=self.timeout)
        return self._transport(request, timeout=self.timeout)

    @staticmethod
    def _response_headers(response: _ResponseLike) -> dict[str, str]:
        headers = getattr(response, "headers", {}) or {}
        if hasattr(headers, "items"):
            return {str(key): str(value) for key, value in headers.items()}
        return {}

    @staticmethod
    def _decode_payload(raw: bytes, headers: Mapping[str, str], url: str) -> JsonValue:
        if not raw:
            return None
        charset = "utf-8"
        content_type = _header(headers, "Content-Type") or ""
        match = re.search(r"charset=([^;\s]+)", content_type, flags=re.IGNORECASE)
        if match:
            charset = match.group(1).strip("\"'")
        try:
            text = raw.decode(charset)
        except (LookupError, UnicodeDecodeError) as exc:
            raise GitLabResponseError(f"Could not decode GitLab response from {url}") from exc
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise GitLabResponseError(f"GitLab returned invalid JSON from {url}") from exc

    def request_with_metadata(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: JsonValue = None,
        headers: Mapping[str, str] | None = None,
    ) -> GitLabResponse:
        """Perform a request and return decoded data together with HTTP metadata."""

        method = method.upper().strip()
        if not method:
            raise ValueError("method must not be empty")
        url = self.build_url(path, params)
        request_headers = {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
            **self._auth_headers(),
            **dict(headers or {}),
        }
        body: bytes | None = None
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        request = Request(url, data=body, headers=request_headers, method=method)

        try:
            response = self._open(request)
            try:
                raw = response.read()
                response_headers = self._response_headers(response)
                status_value = getattr(response, "status", None)
                if status_value is None:
                    status_value = response.getcode()
                status = int(status_value)
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
        except HTTPError as exc:
            error_headers = self._response_headers(exc)
            try:
                raw = exc.read()
            finally:
                exc.close()
            try:
                payload = self._decode_payload(raw, error_headers, url)
            except GitLabResponseError:
                payload = raw.decode("utf-8", errors="replace") or None
            message = _json_error_message(payload, str(exc.reason))
            raise GitLabHTTPError(
                exc.code,
                message,
                method=method,
                url=url,
                payload=payload,
            ) from exc
        except OSError as exc:
            reason = getattr(exc, "reason", exc)
            raise GitLabConnectionError(
                f"Could not connect to GitLab for {method} {url}: {reason}"
            ) from exc

        if not 200 <= status < 300:
            try:
                payload = self._decode_payload(raw, response_headers, url)
            except GitLabResponseError:
                payload = raw.decode("utf-8", errors="replace") or None
            raise GitLabHTTPError(
                status,
                _json_error_message(payload, "unexpected HTTP response"),
                method=method,
                url=url,
                payload=payload,
            )

        payload = self._decode_payload(raw, response_headers, url)
        return GitLabResponse(payload, status, response_headers, url)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: JsonValue = None,
        headers: Mapping[str, str] | None = None,
    ) -> JsonValue:
        return self.request_with_metadata(
            method,
            path,
            params=params,
            json_body=json_body,
            headers=headers,
        ).data

    def get(self, path: str, params: Mapping[str, Any] | None = None) -> JsonValue:
        return self.request("GET", path, params=params)

    def post(
        self,
        path: str,
        json_body: JsonValue = None,
        params: Mapping[str, Any] | None = None,
    ) -> JsonValue:
        return self.request("POST", path, params=params, json_body=json_body)

    def put(
        self,
        path: str,
        json_body: JsonValue = None,
        params: Mapping[str, Any] | None = None,
    ) -> JsonValue:
        return self.request("PUT", path, params=params, json_body=json_body)

    def delete(self, path: str, params: Mapping[str, Any] | None = None) -> JsonValue:
        return self.request("DELETE", path, params=params)

    @staticmethod
    def _next_link(link_header: str | None) -> str | None:
        if not link_header:
            return None
        for url, relation in re.findall(r'<([^>]+)>\s*;\s*rel\s*=\s*"?([^";,\s]+)', link_header):
            if relation.casefold() == "next":
                return url
        return None

    @staticmethod
    def _url_with_page(url: str, page: int | str) -> str:
        parsed = urlparse(url)
        query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "page"]
        query.append(("page", str(page)))
        return urlunparse(parsed._replace(query=urlencode(query)))

    def iter_pages(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        max_pages: int | None = None,
    ) -> Iterator[list[Any]]:
        """Yield list responses while following GitLab pagination metadata."""

        if max_pages is not None and max_pages < 1:
            raise ValueError("max_pages must be at least one")
        query = dict(params or {})
        query.setdefault("per_page", self.per_page)
        query.setdefault("page", 1)
        next_url = self.build_url(path, query)
        seen: set[str] = set()
        page_count = 0

        while next_url:
            if next_url in seen:
                raise GitLabResponseError("GitLab returned a cyclic pagination link")
            seen.add(next_url)
            response = self.request_with_metadata("GET", next_url)
            if not isinstance(response.data, list):
                raise GitLabResponseError(f"Expected a list from paginated endpoint {response.url}")
            page = response.data
            yield page
            page_count += 1
            if max_pages is not None and page_count >= max_pages:
                return

            link_next = self._next_link(_header(response.headers, "Link"))
            if link_next:
                # build_url validates that an absolute link keeps the configured origin.
                next_url = self.build_url(urljoin(response.url, link_next))
                continue

            next_page = _header(response.headers, "X-Next-Page")
            if next_page is not None:
                next_url = self._url_with_page(response.url, next_page) if next_page else ""
                continue

            current = _header(response.headers, "X-Page")
            total = _header(response.headers, "X-Total-Pages")
            if current and total:
                try:
                    current_page = int(current)
                    total_pages = int(total)
                except ValueError as exc:
                    raise GitLabResponseError(
                        "GitLab returned invalid numeric pagination headers"
                    ) from exc
                next_url = (
                    self._url_with_page(response.url, current_page + 1)
                    if current_page < total_pages
                    else ""
                )
                continue

            # Some GitLab-compatible installations omit pagination headers.  In
            # that case, a short page is the only reliable completion signal.
            requested_per_page = int(query.get("per_page", self.per_page))
            if len(page) < requested_per_page:
                return
            current_page = int(dict(parse_qsl(urlparse(response.url).query)).get("page", 1))
            next_url = self._url_with_page(response.url, current_page + 1)

    def paginate(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        max_pages: int | None = None,
    ) -> Iterator[Any]:
        """Yield every item from a paginated list endpoint."""

        for page in self.iter_pages(path, params, max_pages=max_pages):
            yield from page

    def get_all(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        max_pages: int | None = None,
    ) -> list[Any]:
        return list(self.paginate(path, params, max_pages=max_pages))

    # Endpoint helpers keep URL encoding consistent for callers and collectors.
    def get_projects(self, params: Mapping[str, Any] | None = None) -> list[Any]:
        return self.get_all("projects", params)

    def get_project(self, project_id: str | int) -> JsonValue:
        return self.get(self.project_endpoint(project_id))

    def get_project_pipelines(
        self, project_id: str | int, params: Mapping[str, Any] | None = None
    ) -> list[Any]:
        return self.get_all(self.project_endpoint(project_id, "pipelines"), params)

    def get_pipeline_jobs(
        self,
        project_id: str | int,
        pipeline_id: str | int,
        params: Mapping[str, Any] | None = None,
    ) -> list[Any]:
        suffix = f"pipelines/{self.encode_path_segment(pipeline_id)}/jobs"
        return self.get_all(self.project_endpoint(project_id, suffix), params)

    def get_project_jobs(
        self, project_id: str | int, params: Mapping[str, Any] | None = None
    ) -> list[Any]:
        return self.get_all(self.project_endpoint(project_id, "jobs"), params)

    def get_project_branches(
        self, project_id: str | int, params: Mapping[str, Any] | None = None
    ) -> list[Any]:
        return self.get_all(self.project_endpoint(project_id, "repository/branches"), params)

    def get_project_commits(
        self, project_id: str | int, params: Mapping[str, Any] | None = None
    ) -> list[Any]:
        return self.get_all(self.project_endpoint(project_id, "repository/commits"), params)


__all__ = [
    "GitLabClient",
    "GitLabClientError",
    "GitLabConnectionError",
    "GitLabHTTPError",
    "GitLabResponse",
    "GitLabResponseError",
]
