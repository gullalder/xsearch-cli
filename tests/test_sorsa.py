"""Offline tests for explicit provider selection."""
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch
from urllib.error import HTTPError

from xsearch_cli import client
from xsearch_cli.cli import main


def response(value):
    return io.BytesIO(json.dumps(value).encode())


@patch("xsearch_cli.client.urlopen")
class SorsaTests(unittest.TestCase):
    def test_paging_and_rendering(self, send):
        tweet = {"id": "2001923411840528641", "full_text": "hello", "likes_count": 7,
                 "user": {"username": "example"}, "created_at": "Mon Jan 15 10:30:00 +0000 2024"}
        send.side_effect = [response({"tweets": [tweet], "next_cursor": "c1"}),
                            response({"tweets": [tweet, {"id": "2", "user": None}]})]
        out = io.StringIO()
        with patch.dict(os.environ, {"SORSA_API_KEY": "new", "TWITTERAPI_IO_API_KEY": "old"}):
            with redirect_stdout(out):
                self.assertEqual(main(["hello", "--pages", "3", "--provider", "sorsa"]), 0)
        self.assertEqual(send.call_count, 2)
        for n, call in enumerate(send.call_args_list):
            req = call.args[0]
            self.assertEqual(req.full_url, "https://api.sorsa.io/v3/search-tweets")
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.get_header("Apikey"), "new")
            self.assertIsNone(req.get_header("X-api-key"))
            data = {"query": "hello", "order": "latest"}
            if n:
                data["next_cursor"] = "c1"
            self.assertEqual(json.loads(req.data), data)
        self.assertEqual(out.getvalue().count("/status/2001923411840528641"), 1)
        self.assertIn("likes 7", out.getvalue())
        self.assertIn("@example", out.getvalue())

    def test_legacy_key_is_never_reused(self, send):
        with patch.dict(os.environ, {"TWITTERAPI_IO_API_KEY": "old"}, clear=True):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(["hello", "--provider", "sorsa"]), 2)
        send.assert_not_called()

    def test_repeated_cursor(self, send):
        send.side_effect = [response({"tweets": [], "next_cursor": "repeat"}) for _ in range(2)]
        with self.assertRaisesRegex(client.APIError, "repeated"):
            client.search("hello", "new", max_pages=3, provider="sorsa")

    def test_null_cursor(self, send):
        send.return_value = response({"tweets": [], "next_cursor": None})
        result = client.search("hello", "new", max_pages=3, provider="sorsa")
        self.assertFalse(result.has_next_page)
        self.assertEqual(result.pages_fetched, 1)

    def test_malformed_payload_is_an_error(self, send):
        send.return_value = response({"status": "error"})
        with self.assertRaises(client.APIError):
            client.search("hello", "new", provider="sorsa")

    def test_410_does_not_switch_automatically(self, send):
        send.side_effect = HTTPError(client.API_ENDPOINT, 410, "Gone", {}, None)
        with self.assertRaisesRegex(client.APIError, "410"):
            client.search("hello", "old")
        self.assertEqual(send.call_count, 1)
