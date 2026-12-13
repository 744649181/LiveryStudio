"""Local wire-protocol, credential and draft checks for the distributed workbench."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import studio_model


class ModelTest(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        folder = resources.enter_context(tempfile.TemporaryDirectory())
        self.preferences = Path(folder) / "settings.json"
        resources.enter_context(patch.dict(os.environ, {"WT_LIVERY_STUDIO_SETTINGS": str(self.preferences),
                                                        "NO_PROXY": "127.0.0.1"}))
        self.log = []
        draft = {"summary": "白色编号", "operations": [
            {"op": "add_text", "scope": "", "text_spec": {"text": "07", "fill": "#ffffff"}, "width": 160}]}
        self.reply = json.dumps(draft, ensure_ascii=False)
        test = self

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.log.append((self.path, self.headers, body))
                if self.path.startswith("/redirect"):
                    self.send_response(307)
                    self.send_header("Location", test.base_url + "/unexpected")
                    self.end_headers()
                    return
                if self.path.endswith("/chat/completions"):
                    result = {"choices": [{"message": {"content": test.reply}}]}
                elif self.path.endswith("/responses"):
                    result = {"output": [{"type": "reasoning"}, {"type": "message", "content": [
                        {"type": "output_text", "text": test.reply}]}]}
                elif self.path.endswith("/messages"):
                    result = {"content": [{"type": "thinking"}, {"type": "text", "text": test.reply}]}
                else:
                    self.send_error(404)
                    return
                raw = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        self.base_url = f"http://127.0.0.1:{server.server_port}"
        self.settings = {"model": "local-sample", "base_url": self.base_url, "protocol": "chat_completions"}
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def test_wire_formats_and_selection(self):
        for protocol, route in studio_model._ROUTES.items():
            with self.subTest(protocol=protocol):
                args = {**self.settings, "protocol": protocol}
                self.assertTrue(studio_model.test_connection({**args, "api_key": "fake-test-token"})["ok"])
                path, headers, body = self.log[-1]
                self.assertEqual(path, "/v1" + route)
                self.assertEqual(body["model"], args["model"])
                self.assertEqual(headers["x-api-key"] if protocol == "anthropic" else headers["Authorization"],
                                 "fake-test-token" if protocol == "anthropic" else "Bearer fake-test-token")
                self.assertIsNone(headers["Authorization"] if protocol == "anthropic" else headers["x-api-key"])
                if protocol == "responses":
                    self.assertIn("input", body)
                    self.assertIs(body["store"], False)
                if protocol in ("anthropic", "anthropic_bearer"):
                    self.assertEqual(headers["anthropic-version"], "2023-06-01")
                studio_model.save_settings(args)
                result = studio_model.generate_proposal("加编号", {"scope": ["面板/A"], "view": "左侧"})
                self.assertEqual(result["operations"][0]["scope"], ["面板/A"])
                self.assertEqual(result["operations"][0]["view"], "左侧")
                self.assertEqual(studio_model._endpoint(protocol, self.base_url + path), self.base_url + path)
                studio_model.request_json(studio_model.model_connection(), "check", {"image": 1}, ["test-image"])
                wire = self.log[-1][2]
                parts = (wire["input"] if protocol == "responses" else wire["messages"])[-1]["content"]
                if protocol.startswith("anthropic"):
                    self.assertEqual(parts[0]["source"], {"type": "base64", "media_type": "image/png", "data": "test-image"})
                else:
                    url = "data:image/png;base64,test-image"
                    self.assertEqual(parts[1]["image_url"], url if protocol == "responses" else {"url": url})
                    self.assertEqual(parts[1]["type"], "input_image" if protocol == "responses" else "image_url")

    @unittest.skipUnless(os.name == "nt", "Windows credential storage")
    def test_protected_key_lifecycle(self):
        token = "test-secret-abc"
        public = studio_model.save_settings({**self.settings, "api_key": token})
        self.assertTrue(public["has_api_key"])
        self.assertEqual(studio_model.get_settings(), public)
        self.assertNotIn(token, self.preferences.with_name("model-settings.json").read_text(encoding="utf8"))
        self.assertNotIn("protected_key", public)
        studio_model.test_connection({})
        self.assertEqual(self.log[-1][1]["Authorization"], "Bearer " + token)
        studio_model.test_connection({"base_url": self.base_url + "/different"})
        self.assertIsNone(self.log[-1][1]["Authorization"])
        self.assertTrue(studio_model.get_settings()["has_api_key"])
        self.assertFalse(studio_model.save_settings({"api_key": ""})["has_api_key"])
        studio_model.test_connection({})
        self.assertIsNone(self.log[-1][1]["Authorization"])

    def test_redirect_and_malformed_or_unsafe_output(self):
        with self.assertRaisesRegex(ValueError, "307"):
            studio_model.test_connection({**self.settings, "base_url": self.base_url + "/redirect", "api_key": "secret"})
        self.assertEqual(len(self.log), 1)
        studio_model.save_settings(self.settings)
        self.reply = "not a draft"
        with self.assertRaisesRegex(ValueError, "JSON"):
            studio_model.generate_proposal("加文字", {})
        for op in ({"op": "relink_asset", "path": "hidden.png"},
                   {"op": "add_text", "text_spec": {"text": "07", "font": "remote-path"}},
                   {"op": "add_decal", "asset_id": "unknown"},
                   {"op": "update_node", "id": "n", "changes": {"asset_id": "file"}}):
            with self.subTest(op=op):
                self.reply = json.dumps({"summary": "修改", "operations": [op]})
                with self.assertRaises(ValueError):
                    studio_model.generate_proposal("加文字", {"layers": [{"id": "n"}]})


if __name__ == "__main__":
    unittest.main()
