import hashlib
import io
import json
import os
import unittest
import urllib.error
from email.message import Message
from unittest import mock

from scripts import gh_http


class _FakeResponse:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://example.test/x", code, f"HTTP {code}", headers, io.BytesIO(b""))


class TestGhHttp(unittest.TestCase):
    def test_github_headers_with_and_without_token(self) -> None:
        h_anon = gh_http.github_headers(user_agent="ua-test")
        self.assertEqual(h_anon["Accept"], "application/vnd.github+json")
        self.assertEqual(h_anon["User-Agent"], "ua-test")
        self.assertNotIn("Authorization", h_anon)

        h_auth = gh_http.github_headers("  tok123  ", user_agent="ua-test")
        self.assertEqual(h_auth["Authorization"], "Bearer tok123")

    def test_env_github_token_precedence(self) -> None:
        with mock.patch.dict(os.environ, {"GH_TOKEN": "gh-tok", "GITHUB_TOKEN": "g-tok"}, clear=True):
            self.assertEqual(gh_http.env_github_token("explicit"), "explicit")
            self.assertEqual(gh_http.env_github_token(), "gh-tok")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "g-tok"}, clear=True):
            self.assertEqual(gh_http.env_github_token(), "g-tok")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(gh_http.env_github_token(), "")

    def test_http_get_bytes_retries_5xx_and_succeeds(self) -> None:
        calls = 0

        def fake_urlopen(req, timeout=20):
            nonlocal calls
            calls += 1
            if calls < 3:
                raise _http_error(503)
            return _FakeResponse(b"ok-body")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch("time.sleep"):
            out = gh_http.http_get_bytes("https://example.test/api", retries=3, backoff=0.01)
        self.assertEqual(out, b"ok-body")
        self.assertEqual(calls, 3)

    def test_http_get_bytes_does_not_retry_404(self) -> None:
        calls = 0

        def fake_urlopen(req, timeout=20):
            nonlocal calls
            calls += 1
            raise _http_error(404)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch("time.sleep"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                gh_http.http_get_bytes("https://example.test/missing", retries=3, backoff=0.01)
        self.assertEqual(ctx.exception.code, 404)
        self.assertEqual(calls, 1)

    def test_http_get_bytes_retries_429_with_retry_after(self) -> None:
        calls = 0
        sleeps: list[float] = []

        def fake_urlopen(req, timeout=20):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _http_error(429, retry_after="4")
            return _FakeResponse(b"ok")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
            "time.sleep", side_effect=sleeps.append
        ):
            out = gh_http.http_get_text("https://example.test/rate", retries=2, backoff=1.0)
        self.assertEqual(out, "ok")
        self.assertEqual(sleeps, [4.0])

    def test_fetch_github_releases_validates_repo_and_filters_items(self) -> None:
        with self.assertRaises(ValueError):
            gh_http.fetch_github_releases("invalid-repo")

        payload = [{"tag_name": "v1"}, "ignore-non-dict", {"tag_name": "v2"}]

        def fake_getter(url, headers=None):
            self.assertIn("per_page=50", url)
            self.assertEqual((headers or {}).get("Authorization"), "Bearer secret")
            return json.dumps(payload)

        rels = gh_http.fetch_github_releases("owner/repo", token="secret", per_page=50, getter=fake_getter)
        self.assertEqual([r["tag_name"] for r in rels], ["v1", "v2"])

    def test_stream_sha256_retries_and_hashes(self) -> None:
        payload = b"hello-toolchain-bytes"
        calls = 0

        def fake_urlopen(req, timeout=300):
            nonlocal calls
            calls += 1
            if calls == 1:
                return _FakeResponse(b"")  # 0 bytes triggers retry
            return _FakeResponse(payload)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch("time.sleep"):
            digest, size = gh_http.stream_sha256("https://example.test/clang.tar.xz", retries=2, backoff=0.01)
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(size, len(payload))
        self.assertEqual(calls, 2)

    def test_parse_telegram_targets_and_send_with_retry(self) -> None:
        self.assertEqual(
            gh_http.parse_telegram_targets("-100123:42, @chan 999", default_topic="7"),
            [("-100123", "42"), ("@chan", "7"), ("999", "7")],
        )
        self.assertEqual(
            gh_http.parse_telegram_targets("12345", default_topic="abc"),
            [("12345", "")],
        )

        class _OkResp(_FakeResponse):
            status = 200

        seen: list[bytes] = []
        calls = 0

        def fake_urlopen(req, timeout=20):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _http_error(502)
            seen.append(req.data)
            return _OkResp(b'{"ok":true}')

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch("time.sleep"):
            sent = gh_http.send_telegram_text("tok", "-1001:9, 2002", "hello world", default_topic="5", retries=2, backoff=0.01)
        self.assertEqual(sent, 2)
        self.assertEqual(calls, 3)
        self.assertIn(b"message_thread_id=9", seen[0])
        self.assertIn(b"message_thread_id=5", seen[1])


if __name__ == "__main__":
    unittest.main()
