"""Contract tests for the Core (X-API-Key) and Atlas (Bearer) adapters.

Uses a local fake HTTP server; no network access required.
"""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from heimdall.adapters import (
    ATLAS_TOKEN_ENV,
    ATLAS_URL_ENV,
    CORE_KEY_ENV,
    CORE_URL_ENV,
    DeliveryRefused,
    deliver_to_atlas,
    deliver_to_core,
)
from heimdall.verdict import VerdictValidationError, build_verdict

VERDICT = build_verdict(
    command=["python3", "eval/harmless_behavior.py"],
    counts={"read": 9000, "write": 4000, "open": 2000},
    total_syscalls=15000,
    verdict="CLEAN",
    infected_probability=0.12,
    threshold_used=0.83,
    threshold_rationale="max F1 on out-of-fold probabilities (test)",
    model_version="heimdall-rf-2.0",
    timestamp="2026-11-28T00:00:00Z",
)


class FakeServer:
    def __init__(self, status: int = 200):
        self.requests: list[dict] = []
        self.status = status
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                server.requests.append(
                    {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                )
                self.send_response(server.status)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address
        return f"http://127.0.0.1:{port}/ingest"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def env_for(url: str, key_env: str, url_env: str, credential: str = "secret-123"):
    return {url_env: url, key_env: credential}


class CoreAdapterTests(unittest.TestCase):
    def test_delivers_with_x_api_key(self):
        server = FakeServer(200)
        try:
            ok = deliver_to_core(VERDICT, env=env_for(server.url, CORE_KEY_ENV, CORE_URL_ENV))
            self.assertTrue(ok)
            self.assertEqual(len(server.requests), 1)
            self.assertEqual(server.requests[0]["headers"].get("x-api-key"), "secret-123")
            self.assertNotIn("authorization", server.requests[0]["headers"])
            self.assertEqual(json.loads(server.requests[0]["body"])["verdict"], "CLEAN")
        finally:
            server.close()

    def test_4xx_is_not_retried(self):
        server = FakeServer(400)
        try:
            ok = deliver_to_core(VERDICT, env=env_for(server.url, CORE_KEY_ENV, CORE_URL_ENV))
            self.assertFalse(ok)
            self.assertEqual(len(server.requests), 1)
        finally:
            server.close()

    def test_5xx_is_retried_then_gives_up(self):
        server = FakeServer(500)
        try:
            ok = deliver_to_core(VERDICT, env=env_for(server.url, CORE_KEY_ENV, CORE_URL_ENV))
            self.assertFalse(ok)
            self.assertEqual(len(server.requests), 3)  # 1 try + 2 retries
        finally:
            server.close()

    def test_unset_destination_skips_delivery(self):
        self.assertFalse(deliver_to_core(VERDICT, env={}))

    def test_credential_is_never_logged(self):
        server = FakeServer(200)
        try:
            with self.assertLogs("heimdall.adapters", level="INFO") as captured:
                deliver_to_core(VERDICT, env=env_for(server.url, CORE_KEY_ENV, CORE_URL_ENV))
            self.assertNotIn("secret-123", "\n".join(captured.output))
        finally:
            server.close()

    def test_embedded_credentials_in_url_are_refused(self):
        with self.assertRaises(DeliveryRefused):
            deliver_to_core(
                VERDICT,
                env={CORE_URL_ENV: "https://user:pass@example.com/hook", CORE_KEY_ENV: "k"},
            )

    def test_integrity_headers_do_not_leak_across_targets(self):
        server = FakeServer(200)
        try:
            deliver_to_atlas(VERDICT, env=env_for(server.url, ATLAS_TOKEN_ENV, ATLAS_URL_ENV, "tok-abc"))
            self.assertEqual(server.requests[0]["headers"].get("authorization"), "Bearer tok-abc")
            self.assertNotIn("x-api-key", server.requests[0]["headers"])
        finally:
            server.close()


class AtlasAdapterTests(unittest.TestCase):
    def test_delivers_with_bearer_token(self):
        server = FakeServer(200)
        try:
            ok = deliver_to_atlas(VERDICT, env=env_for(server.url, ATLAS_TOKEN_ENV, ATLAS_URL_ENV, "tok-abc"))
            self.assertTrue(ok)
            self.assertEqual(server.requests[0]["headers"].get("authorization"), "Bearer tok-abc")
        finally:
            server.close()

    def test_invalid_verdict_is_never_sent(self):
        server = FakeServer(200)
        try:
            with self.assertRaises(VerdictValidationError):
                deliver_to_atlas({"not": "a verdict"}, env=env_for(server.url, ATLAS_TOKEN_ENV, ATLAS_URL_ENV))
            self.assertEqual(server.requests, [])
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
