from __future__ import annotations

import json
import socket
import unittest
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

from src.gitlab_client import (
    GitLabClient,
    GitLabConnectionError,
    GitLabHTTPError,
    GitLabResponseError,
)


class FakeResponse:
    def __init__(self, payload, *, status=200, headers=None):
        self._body = (
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload).encode("utf-8")
        )
        self.status = status
        self.headers = headers or {"Content-Type": "application/json"}

    def read(self):
        return self._body

    def getcode(self):
        return self.status


class QueueTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.timeouts = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        self.timeouts.append(timeout)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class GitLabClientTests(unittest.TestCase):
    def test_builds_api_url_encodes_parameters_and_private_token(self):
        transport = QueueTransport(FakeResponse({"ok": True}))
        client = GitLabClient(
            "https://gitlab.example/",
            "secret",
            opener=transport,
            timeout=7,
        )

        result = client.get(
            GitLabClient.project_endpoint("platform/team repo"),
            {"statistics": True, "tag": ["a b", "c"], "ignored": None},
        )

        self.assertEqual(result, {"ok": True})
        request = transport.requests[0]
        parsed = urlparse(request.full_url)
        self.assertEqual(parsed.path, "/api/v4/projects/platform%2Fteam%20repo")
        self.assertEqual(
            parse_qs(parsed.query),
            {"statistics": ["true"], "tag": ["a b", "c"]},
        )
        self.assertEqual(request.get_header("Private-token"), "secret")
        self.assertEqual(transport.timeouts, [7.0])

    def test_supports_full_api_url_and_bearer_auth(self):
        transport = QueueTransport(FakeResponse([]))
        client = GitLabClient(
            "https://gitlab.example/api/v4",
            "oauth-token",
            auth_type="bearer",
            transport=transport,
        )

        client.get("projects")

        self.assertEqual(
            transport.requests[0].full_url,
            "https://gitlab.example/api/v4/projects",
        )
        self.assertEqual(
            transport.requests[0].get_header("Authorization"),
            "Bearer oauth-token",
        )

    def test_paginates_using_x_next_page_header(self):
        transport = QueueTransport(
            FakeResponse([{"id": 1}, {"id": 2}], headers={"X-Next-Page": "2"}),
            FakeResponse([{"id": 3}], headers={"X-Next-Page": ""}),
        )
        client = GitLabClient(
            "https://gitlab.example", per_page=2, transport=transport
        )

        records = client.get_all("projects", {"membership": True})

        self.assertEqual([record["id"] for record in records], [1, 2, 3])
        first_query = parse_qs(urlparse(transport.requests[0].full_url).query)
        second_query = parse_qs(urlparse(transport.requests[1].full_url).query)
        self.assertEqual(first_query["page"], ["1"])
        self.assertEqual(second_query["page"], ["2"])
        self.assertEqual(second_query["membership"], ["true"])

    def test_paginates_using_link_header(self):
        next_url = "https://gitlab.example/api/v4/projects?page=2&per_page=1"
        transport = QueueTransport(
            FakeResponse([{"id": 1}], headers={"Link": f'<{next_url}>; rel="next"'}),
            FakeResponse([{"id": 2}], headers={"X-Next-Page": ""}),
        )
        client = GitLabClient(
            "https://gitlab.example", per_page=1, transport=transport
        )

        self.assertEqual(client.get_all("projects"), [{"id": 1}, {"id": 2}])
        self.assertEqual(transport.requests[1].full_url, next_url)

    def test_falls_back_to_page_length_when_headers_are_absent(self):
        transport = QueueTransport(
            FakeResponse([1, 2]), FakeResponse([], headers={})
        )
        client = GitLabClient(
            "https://gitlab.example", per_page=2, transport=transport
        )

        self.assertEqual(client.get_all("projects"), [1, 2])
        self.assertEqual(len(transport.requests), 2)

    def test_raises_clear_error_for_non_list_paginated_response(self):
        client = GitLabClient(
            "https://gitlab.example", transport=QueueTransport(FakeResponse({"id": 1}))
        )
        with self.assertRaisesRegex(GitLabResponseError, "Expected a list"):
            client.get_all("projects")

    def test_raises_http_error_with_decoded_gitlab_message(self):
        headers = Message()
        headers["Content-Type"] = "application/json"
        error = HTTPError(
            "https://gitlab.example/api/v4/projects",
            403,
            "Forbidden",
            headers,
            BytesIO(b'{"message":"insufficient scope"}'),
        )
        client = GitLabClient(
            "https://gitlab.example", transport=QueueTransport(error)
        )

        with self.assertRaises(GitLabHTTPError) as raised:
            client.get("projects")

        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(raised.exception.payload, {"message": "insufficient scope"})
        self.assertIn("insufficient scope", str(raised.exception))

    def test_rejects_invalid_json_and_wraps_connection_errors(self):
        malformed = GitLabClient(
            "https://gitlab.example",
            transport=QueueTransport(
                FakeResponse(b"not json", headers={"Content-Type": "application/json"})
            ),
        )
        with self.assertRaises(GitLabResponseError):
            malformed.get("projects")

        disconnected = GitLabClient(
            "https://gitlab.example",
            transport=QueueTransport(URLError(socket.gaierror("offline"))),
        )
        with self.assertRaises(GitLabConnectionError):
            disconnected.get("projects")

    def test_serializes_json_request_body(self):
        transport = QueueTransport(FakeResponse({}, status=201))
        client = GitLabClient("https://gitlab.example", transport=transport)

        client.post("projects", {"name": "analytics"})

        request = transport.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(json.loads(request.data), {"name": "analytics"})
        self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_validates_configuration_and_cross_origin_links(self):
        with self.assertRaises(ValueError):
            GitLabClient("gitlab.example")
        with self.assertRaises(ValueError):
            GitLabClient("https://gitlab.example", per_page=101)
        client = GitLabClient("https://gitlab.example")
        with self.assertRaisesRegex(ValueError, "configured GitLab origin"):
            client.build_url("https://attacker.example/api/v4/projects")


if __name__ == "__main__":
    unittest.main()
