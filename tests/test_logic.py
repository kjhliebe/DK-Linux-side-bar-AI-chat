# -*- coding: utf-8 -*-
"""ai_bar.py 논리 검증 + 헤드리스 GUI 스모크 테스트.

실행:  cd projects/linux-ai-bar && python3 -m unittest discover -s tests -v
"""

import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import ai_bar  # noqa: E402
import fake_tk  # noqa: E402


# ---------------------------------------------------------------------------
# 가짜 Ollama HTTP 서버
# ---------------------------------------------------------------------------
TAGS_PAYLOAD = {
    "models": [
        {"name": "qwen2.5-coder:1.5b", "model": "qwen2.5-coder:1.5b",
         "size": 986000000, "details": {"family": "qwen2", "parameter_size": "1.5B"}},
        {"name": "llama3.2:3b", "model": "llama3.2:3b", "size": 2019000000,
         "details": {"family": "llama"}},
        {"name": "llava:7b", "size": 4700000000},
        {"name": "qwen2.5-coder:1.5b"},  # 중복
    ]
}


class MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            self.server.call_count += 1
            self._send(200, json.dumps(self.server.tags).encode())
        elif self.path == "/api/version":
            self._send(200, b'{"version":"0.5.0"}')
        else:
            self._send(404, b'{"error":"not found"}')

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}
        if self.path != "/api/chat":
            self._send(404, b'{"error":"not found"}')
            return
        self.server.requests.append(payload)
        script = self.server.pick(payload)

        if isinstance(script, tuple):  # (status, body)
            status, body = script
            self._send(status, body.encode())
            return
        if isinstance(script, Exception):
            raise script

        text = str(script)
        lines = []
        for i in range(0, len(text), 5):  # 5글자씩 스트리밍
            lines.append(json.dumps({"model": payload.get("model"),
                                     "message": {"role": "assistant", "content": text[i:i + 5]},
                                     "done": False}, ensure_ascii=False))
        lines.append(json.dumps({"model": payload.get("model"), "message": {"role": "assistant", "content": ""},
                                 "done": True, "eval_count": 10}, ensure_ascii=False))
        body = ("\n".join(lines) + "\n").encode("utf-8")
        self._send(200, body, ctype="application/x-ndjson")


class MockOllama(ThreadingHTTPServer):
    def __init__(self, tags=None, responses=None):
        super().__init__(("127.0.0.1", 0), MockHandler)
        self.tags = tags if tags is not None else TAGS_PAYLOAD
        self.responses = list(responses or [])
        self.requests = []
        self.call_count = 0
        self._lock = threading.Lock()
        self._thread = None

    @property
    def url(self):
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

    def pick(self, payload):
        with self._lock:
            if self.responses:
                return self.responses.pop(0)
        last_user = ""
        for msg in reversed(payload.get("messages") or []):
            if msg.get("role") == "user":
                last_user = msg.get("content") or ""
                break
        return f"알겠습니다: {last_user[:20]}"

    def start(self):
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()


class MockCloudHandler(BaseHTTPRequestHandler):
    """OpenAI 호환(/v1/chat/completions) · Anthropic(/v1/messages) 대역."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.paths.append(self.path)
        self.server.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
        if self.server.error:
            code, body = self.server.error
            self._send(code, body.encode())
            return
        if self.path.endswith("/models"):
            self._send(200, json.dumps({"data": [{"id": m} for m in self.server.model_ids]}).encode())
        else:
            self._send(404, b'{"error":{"message":"not found"}}')

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}
        self.server.paths.append(self.path)
        self.server.requests.append(payload)
        self.server.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
        if self.server.error:
            code, body = self.server.error
            self._send(code, body.encode())
            return
        text = self.server.next_text(payload)
        if self.path.endswith("/messages"):
            events = [{"type": "message_start", "message": {"id": "msg_1"}}]
            for i in range(0, len(text), 4):
                events.append({"type": "content_block_delta", "index": 0,
                               "delta": {"type": "text_delta", "text": text[i:i + 4]}})
            events.append({"type": "message_stop"})
            body = "".join(
                f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events
            ).encode("utf-8")
        else:
            parts = []
            for i in range(0, len(text), 4):
                parts.append("data: " + json.dumps(
                    {"choices": [{"delta": {"content": text[i:i + 4]}}]}, ensure_ascii=False) + "\n\n")
            parts.append("data: [DONE]\n\n")
            body = "".join(parts).encode("utf-8")
        self._send(200, body, ctype="text/event-stream")


class MockCloud(ThreadingHTTPServer):
    def __init__(self, model_ids=None, responses=None):
        super().__init__(("127.0.0.1", 0), MockCloudHandler)
        self.model_ids = list(model_ids or ["gpt-4o-mini", "gpt-4o"])
        self.responses = list(responses or [])
        self.requests = []
        self.headers_seen = []
        self.paths = []
        self.error = None
        self._thread = None

    @property
    def url(self):
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

    def next_text(self, payload):
        if self.responses:
            return self.responses.pop(0)
        return "클라우드 응답"

    def start(self):
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()


class FakeRunner:
    def __init__(self, result=None, delay=0.0):
        self.commands = []
        self.result = result or ai_bar.CommandResult(0, "ok\n", "", False, 0.01)
        self.delay = delay

    def run(self, command, timeout=None):
        self.commands.append(command)
        if self.delay:
            time.sleep(self.delay)
        return self.result


# ---------------------------------------------------------------------------
# 순수 로직
# ---------------------------------------------------------------------------
class TestSystemPrompt(unittest.TestCase):
    def test_prompt_is_short(self):
        """초고속 프롬프트: 150 토큰 이내."""
        tokens = ai_bar.estimate_tokens(ai_bar.SYSTEM_PROMPT)
        self.assertLessEqual(tokens, 150, f"시스템 프롬프트가 {tokens} 토큰")
        self.assertGreaterEqual(tokens, 40)
        self.assertLess(len(ai_bar.SYSTEM_PROMPT), 400)

    def test_prompt_mentions_bash_block(self):
        self.assertIn("bash", ai_bar.SYSTEM_PROMPT)


class TestExtractCommands(unittest.TestCase):
    def test_bash_block(self):
        text = "확인합니다.\n```bash\ndf -h\n```\n"
        self.assertEqual(ai_bar.extract_commands(text), ["df -h"])

    def test_multiple_blocks_in_order(self):
        text = "```bash\ncd /tmp\n```\n중간 설명\n```sh\nls -al\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["cd /tmp", "ls -al"])

    def test_cmd_tag(self):
        text = "실행:\n[CMD]uname -a[/CMD]"
        self.assertEqual(ai_bar.extract_commands(text), ["uname -a"])

    def test_language_less_fence(self):
        text = "```\nfree -h\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["free -h"])

    def test_console_and_zsh(self):
        text = "```console\npwd\n```\n```zsh\necho hi\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["pwd", "echo hi"])

    def test_python_block_ignored(self):
        text = "```python\nprint('hi')\n```\n```bash\necho ok\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["echo ok"])

    def test_no_block_returns_empty(self):
        self.assertEqual(ai_bar.extract_commands("그냥 짧은 답변입니다."), [])
        self.assertEqual(ai_bar.extract_commands(""), [])
        self.assertEqual(ai_bar.extract_commands(None), [])

    def test_strips_dollar_prompt(self):
        text = "```bash\n$ ls -al\n$ df -h\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["ls -al\ndf -h"])

    def test_multiline_command_kept(self):
        text = "```bash\ncd /tmp\nmkdir a\nls a\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["cd /tmp\nmkdir a\nls a"])

    def test_truncated_fence_without_closing(self):
        text = "```bash\nsystemctl status ollama"
        self.assertEqual(ai_bar.extract_commands(text), ["systemctl status ollama"])

    def test_duplicate_consecutive_removed(self):
        text = "```bash\necho a\n```\n```bash\necho a\n```"
        self.assertEqual(ai_bar.extract_commands(text), ["echo a"])

    def test_comment_only_block_ignored(self):
        self.assertEqual(ai_bar.extract_commands("```bash\n# 설명만\n```"), [])

    def test_backtick_inside_answer_not_executed(self):
        text = "`ls` 같은 명령을 쓰면 됩니다."
        self.assertEqual(ai_bar.extract_commands(text), [])


class TestTruncate(unittest.TestCase):
    def test_short_unchanged(self):
        self.assertEqual(ai_bar.truncate_output("hello", 100), "hello")

    def test_long_keeps_head_and_tail(self):
        text = "A" * 5000 + "TAILMARK"
        out = ai_bar.truncate_output(text, 1000, head=600, tail=200)
        self.assertLess(len(out), 1100)
        self.assertTrue(out.startswith("A" * 600))
        self.assertIn("생략", out)
        self.assertTrue(out.endswith("TAILMARK"))

    def test_display_of_result(self):
        result = ai_bar.CommandResult(0, "line1\n", "warn\n", False, 0.0123)
        shown = result.display()
        self.assertIn("종료코드 0", shown)
        self.assertIn("stdout:", shown)
        self.assertIn("stderr:", shown)
        self.assertIn("warn", shown)

    def test_timeout_marker(self):
        result = ai_bar.CommandResult(-1, "", "killed", True, 1.0)
        self.assertIn("시간초과", result.display())


class TestTagsParsing(unittest.TestCase):
    def test_parse_sorted_dedup(self):
        names = ai_bar.parse_tags_payload(TAGS_PAYLOAD)
        self.assertEqual(names, ["llama3.2:3b", "llava:7b", "qwen2.5-coder:1.5b"])

    def test_parse_empty(self):
        self.assertEqual(ai_bar.parse_tags_payload({}), [])
        self.assertEqual(ai_bar.parse_tags_payload({"models": []}), [])
        self.assertEqual(ai_bar.parse_tags_payload(None), [])
        self.assertEqual(ai_bar.parse_tags_payload("nope"), [])

    def test_parse_string_entries(self):
        self.assertEqual(ai_bar.parse_tags_payload({"models": ["b:1", "a:2"]}), ["a:2", "b:1"])


class TestAttachments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_file(self):
        p = self.dir / "note.txt"
        p.write_text("안녕\n두번째 줄", encoding="utf-8")
        att = ai_bar.load_attachment(str(p), max_text_chars=100)
        self.assertEqual(att["kind"], "text")
        self.assertIn("두번째 줄", att["text"])
        self.assertFalse(att["truncated"])
        block = ai_bar.attachment_prompt_block(att, 100)
        self.assertIn("note.txt", block)
        self.assertIn("내용 시작", block)

    def test_long_text_truncated(self):
        p = self.dir / "big.log"
        p.write_text("x" * 500, encoding="utf-8")
        att = ai_bar.load_attachment(str(p), max_text_chars=50)
        self.assertTrue(att["truncated"])
        self.assertEqual(len(att["text"]), 50)
        self.assertIn("앞 50자만", ai_bar.attachment_prompt_block(att, 50))

    def test_binary_file(self):
        p = self.dir / "blob.bin"
        p.write_bytes(b"\x00\x01\x02binary")
        att = ai_bar.load_attachment(str(p), max_text_chars=50)
        self.assertTrue(att["binary"])
        self.assertIn("이진 파일", ai_bar.attachment_prompt_block(att, 50))

    def test_image_base64(self):
        p = self.dir / "pic.png"
        raw = b"\x89PNG\r\n\x1a\nfake"
        p.write_bytes(raw)
        att = ai_bar.load_attachment(str(p), max_text_chars=50)
        self.assertEqual(att["kind"], "image")
        self.assertEqual(att["b64"], ai_bar.base64.b64encode(raw).decode())

    def test_build_user_message_mixed(self):
        p = self.dir / "a.txt"
        p.write_text("파일 내용", encoding="utf-8")
        text_att = ai_bar.load_attachment(str(p), 100)
        img = {"kind": "image", "name": "p.png", "path": "/tmp/p.png", "b64": "QUJD", "size": 3}
        content, images, display = ai_bar.build_user_message("봐줘", [text_att, img], 100)
        self.assertEqual(images, ["QUJD"])
        self.assertIn("봐줘", content)
        self.assertIn("파일 내용", content)
        self.assertIn("a.txt", display)
        self.assertIn("p.png", display)

    def test_build_user_message_image_only(self):
        content, images, display = ai_bar.build_user_message("", [{"kind": "image", "name": "x.jpg", "b64": "QQ=="}])
        self.assertEqual(images, ["QQ=="])
        self.assertTrue(content)

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            ai_bar.load_attachment(str(self.dir / "nope.txt"))


class TestConfig(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "config.json")
            cfg = ai_bar.load_config(path)
            self.assertEqual(cfg["ollama_url"], ai_bar.DEFAULT_OLLAMA_URL)
            self.assertFalse(cfg["auto_exec"])
            cfg["model"] = "qwen2.5-coder:1.5b"
            cfg["auto_exec"] = True
            cfg["memo"] = "사용자 메모"
            self.assertTrue(ai_bar.save_config(cfg, path))
            again = ai_bar.load_config(path)
            self.assertEqual(again["model"], "qwen2.5-coder:1.5b")
            self.assertTrue(again["auto_exec"])
            self.assertEqual(again["memo"], "사용자 메모")

    def test_broken_file_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text("{broken", encoding="utf-8")
            cfg = ai_bar.load_config(path)
            self.assertEqual(cfg["width"], ai_bar.DEFAULT_CONFIG["width"])

    def test_legacy_model_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text(json.dumps({"model": "qwen2.5-coder:1.5b"}), encoding="utf-8")
            cfg = ai_bar.load_config(path)
            self.assertEqual(ai_bar.active_model(cfg), "qwen2.5-coder:1.5b")
            self.assertEqual(cfg["provider"], "ollama")

    def test_provider_validation(self):
        cfg = ai_bar.normalize_config({"provider": "weird", "models": {"openai": "gpt-4o"}})
        self.assertEqual(cfg["provider"], "ollama")
        self.assertEqual(cfg["models"]["openai"], "gpt-4o")
        self.assertEqual(cfg["models"]["ollama"], "")


class TestConfigSecurity(unittest.TestCase):
    def test_permissions_0600(self):
        """API 키가 든 설정 파일은 0600, 폴더는 0700."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "linux-ai-bar", "config.json")
            cfg = ai_bar.normalize_config({"provider": "openai", "openai_key": "sk-secret"})
            self.assertTrue(ai_bar.save_config(cfg, path))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)

    def test_key_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            cfg = ai_bar.normalize_config({"provider": "anthropic", "anthropic_key": "sk-ant-1",
                                           "openai_key": "sk-openai"})
            ai_bar.save_config(cfg, path)
            again = ai_bar.load_config(path)
            self.assertEqual(again["provider"], "anthropic")
            self.assertEqual(again["anthropic_key"], "sk-ant-1")
            self.assertEqual(again["openai_key"], "sk-openai")


# ---------------------------------------------------------------------------
# HTTP 클라이언트 (mock 서버)
# ---------------------------------------------------------------------------
class TestOllamaClient(unittest.TestCase):
    def setUp(self):
        self.server = MockOllama().start()
        self.client = ai_bar.OllamaClient(self.server.url, timeout=10)

    def tearDown(self):
        self.server.stop()

    def test_list_models(self):
        names = self.client.list_models()
        self.assertEqual(names, ["llama3.2:3b", "llava:7b", "qwen2.5-coder:1.5b"])

    def test_list_models_connection_error(self):
        client = ai_bar.OllamaClient("http://127.0.0.1:1", timeout=2)
        with self.assertRaises(ai_bar.OllamaError):
            client.list_models()

    def test_chat_stream_joins_and_payload(self):
        self.server.responses = ["안녕하세요! 반갑습니다."]
        pieces = list(self.client.chat_stream("qwen2.5-coder:1.5b", [{"role": "user", "content": "hi"}],
                                              options={"num_ctx": 2048}))
        self.assertGreater(len(pieces), 1, "청크가 여러 개로 스트리밍되어야 함")
        self.assertEqual("".join(pieces), "안녕하세요! 반갑습니다.")
        payload = self.server.requests[0]
        self.assertEqual(payload["model"], "qwen2.5-coder:1.5b")
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["options"]["num_ctx"], 2048)

    def test_chat_error_response(self):
        self.server.responses = [(404, '{"error":"model \'nope\' not found"}')]
        with self.assertRaises(ai_bar.OllamaError) as ctx:
            list(self.client.chat_stream("nope", [{"role": "user", "content": "hi"}]))
        self.assertIn("ollama pull", str(ctx.exception))

    def test_image_error_hint(self):
        self.server.responses = [(400, '{"error":"model does not support images"}')]
        with self.assertRaises(ai_bar.OllamaError) as ctx:
            list(self.client.chat_stream("qwen2.5-coder:1.5b",
                                         [{"role": "user", "content": "이거 봐", "images": ["QQ=="]}]))
        self.assertIn("비전 모델", str(ctx.exception))

    def test_no_model(self):
        with self.assertRaises(ai_bar.OllamaError):
            list(self.client.chat_stream("", [{"role": "user", "content": "hi"}]))


# ---------------------------------------------------------------------------
# 세션 루프
# ---------------------------------------------------------------------------
class TestCloudBackends(unittest.TestCase):
    def setUp(self):
        self.server = MockCloud().start()

    def tearDown(self):
        self.server.stop()

    # --- OpenAI 호환 ---------------------------------------------------
    def test_openai_list_models(self):
        client = ai_bar.OpenAIClient(self.server.url, "sk-test", timeout=10)
        self.assertEqual(client.list_models(), ["gpt-4o", "gpt-4o-mini"])
        self.assertEqual(self.server.paths[-1], "/v1/models")
        self.assertEqual(self.server.headers_seen[-1]["authorization"], "Bearer sk-test")

    def test_openai_v1_base_not_doubled(self):
        client = ai_bar.OpenAIClient(self.server.url + "/v1", "sk-test", timeout=10)
        self.assertEqual(client.list_models(), ["gpt-4o", "gpt-4o-mini"])
        self.assertEqual(self.server.paths[-1], "/v1/models")

    def test_openai_chat_stream(self):
        self.server.responses = ["안녕하세요 클라우드입니다"]
        client = ai_bar.OpenAIClient(self.server.url, "sk-test", timeout=10)
        pieces = list(client.chat_stream("gpt-4o-mini", [
            {"role": "system", "content": ai_bar.SYSTEM_PROMPT},
            {"role": "user", "content": "안녕"},
        ], options={"num_predict": 200}))
        self.assertEqual("".join(pieces), "안녕하세요 클라우드입니다")
        self.assertGreater(len(pieces), 1)
        payload = self.server.requests[-1]
        self.assertEqual(payload["model"], "gpt-4o-mini")
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["max_tokens"], 200)
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertLess(ai_bar.estimate_tokens(payload["messages"][0]["content"]), 160)

    def test_openai_image_content_parts(self):
        self.server.responses = ["사진을 봤습니다"]
        client = ai_bar.OpenAIClient(self.server.url, "sk-test", timeout=10)
        list(client.chat_stream("gpt-4o-mini", [{"role": "user", "content": "이거 봐",
                                                  "images": ["iVBORw0KGgo="]}]))
        content = self.server.requests[-1]["messages"][0]["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(content[1]["type"], "image_url")
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_openai_requires_key(self):
        client = ai_bar.OpenAIClient(self.server.url, "", timeout=10)
        with self.assertRaises(ai_bar.BackendError) as ctx:
            list(client.chat_stream("gpt-4o-mini", [{"role": "user", "content": "hi"}]))
        self.assertIn("API 키", str(ctx.exception))

    def test_openai_401_hint(self):
        self.server.error = (401, '{"error":{"message":"Incorrect API key"}}')
        client = ai_bar.OpenAIClient(self.server.url, "bad", timeout=10)
        with self.assertRaises(ai_bar.BackendError) as ctx:
            list(client.chat_stream("gpt-4o-mini", [{"role": "user", "content": "hi"}]))
        self.assertIn("HTTP 401", str(ctx.exception))
        self.assertIn("API 키", str(ctx.exception))

    # --- Anthropic ------------------------------------------------------
    def test_anthropic_list_models(self):
        client = ai_bar.AnthropicClient(self.server.url, "sk-ant", timeout=10)
        self.assertEqual(client.list_models(), ["gpt-4o", "gpt-4o-mini"])
        headers = self.server.headers_seen[-1]
        self.assertEqual(headers["x-api-key"], "sk-ant")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertEqual(self.server.paths[-1], "/v1/models")

    def test_anthropic_chat_stream_and_payload(self):
        self.server.responses = ["클로드 응답입니다"]
        client = ai_bar.AnthropicClient(self.server.url, "sk-ant", timeout=10)
        pieces = list(client.chat_stream("claude-3-5-haiku-latest", [
            {"role": "system", "content": ai_bar.SYSTEM_PROMPT},
            {"role": "user", "content": "안녕"},
            {"role": "assistant", "content": "네"},
            {"role": "user", "content": "명령 결과"},
        ], options={"num_predict": 300}))
        self.assertEqual("".join(pieces), "클로드 응답입니다")
        payload = self.server.requests[-1]
        self.assertEqual(payload["system"], ai_bar.SYSTEM_PROMPT)
        self.assertEqual(payload["max_tokens"], 300)
        self.assertTrue(payload["stream"])
        self.assertFalse(any(m["role"] == "system" for m in payload["messages"]))
        self.assertEqual([m["role"] for m in payload["messages"]], ["user", "assistant", "user"])

    def test_anthropic_merges_consecutive_roles(self):
        system, convo = ai_bar.AnthropicClient.convert_messages([
            {"role": "user", "content": "a"},
            {"role": "user", "content": "b"},
            {"role": "assistant", "content": "c"},
        ])
        self.assertEqual(system, "")
        self.assertEqual(len(convo), 2)
        self.assertEqual(convo[0]["content"], [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}])

    def test_anthropic_image_block(self):
        system, convo = ai_bar.AnthropicClient.convert_messages([
            {"role": "user", "content": "봐", "images": ["iVBORw0KGgo="]},
        ])
        blocks = convo[0]["content"]
        self.assertEqual(blocks[1]["type"], "image")
        self.assertEqual(blocks[1]["source"]["media_type"], "image/png")
        self.assertEqual(blocks[1]["source"]["data"], "iVBORw0KGgo=")

    def test_anthropic_requires_key(self):
        client = ai_bar.AnthropicClient(self.server.url, "", timeout=10)
        with self.assertRaises(ai_bar.BackendError):
            list(client.chat_stream("claude-3-5-haiku-latest", [{"role": "user", "content": "hi"}]))

    def test_sse_ignores_event_lines(self):
        """Anthropic 은 event: 줄과 data: 줄을 함께 보낸다 — data 만 해석해야 한다."""
        self.server.responses = ["ok"]
        client = ai_bar.AnthropicClient(self.server.url, "k", timeout=10)
        self.assertEqual("".join(client.chat_stream("m", [{"role": "user", "content": "x"}])), "ok")


class TestMakeBackend(unittest.TestCase):
    def test_selection(self):
        self.assertIsInstance(ai_bar.make_backend({"provider": "ollama"}), ai_bar.OllamaClient)
        self.assertIsInstance(ai_bar.make_backend({"provider": "openai", "openai_key": "k"}), ai_bar.OpenAIClient)
        self.assertIsInstance(ai_bar.make_backend({"provider": "anthropic", "anthropic_key": "k"}), ai_bar.AnthropicClient)
        self.assertIsInstance(ai_bar.make_backend({"provider": "unknown"}), ai_bar.OllamaClient)

    def test_image_mime_sniff(self):
        import base64 as b64mod
        png = b64mod.b64encode(b"\x89PNG\r\n\x1a\nxxxx").decode()
        jpg = b64mod.b64encode(b"\xff\xd8\xff\xe0xxxx").decode()
        self.assertEqual(ai_bar.sniff_image_mime(png), "image/png")
        self.assertEqual(ai_bar.sniff_image_mime(jpg), "image/jpeg")


class TestSession(unittest.TestCase):
    def setUp(self):
        self.server = MockOllama().start()
        self.client = ai_bar.OllamaClient(self.server.url, timeout=10)
        self.runner = FakeRunner()

    def tearDown(self):
        self.server.stop()

    def _session(self, **kw):
        params = dict(model="qwen2.5-coder:1.5b", auto_exec=True, max_runs=3, history_limit=8,
                      options={"num_ctx": 2048, "num_predict": 200})
        params.update(kw)
        return ai_bar.Session(self.client, self.runner, **params)

    def test_auto_exec_once_then_summary(self):
        self.server.responses = [
            "확인합니다.\n```bash\necho hi\n```",
            "완료: hi 가 출력되었습니다.",
        ]
        session = self._session()
        events = list(session.run_turn("인사해줘"))
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "user")
        self.assertIn("exec_start", kinds)
        self.assertIn("exec_done", kinds)
        self.assertEqual(kinds[-1], "done")
        self.assertEqual(self.runner.commands, ["echo hi"])
        # 두 번째 요청에는 실행 결과가 들어가 있어야 한다
        second = self.server.requests[1]["messages"]
        self.assertTrue(any("명령 실행 결과" in (m.get("content") or "") for m in second))
        self.assertEqual(session.messages[-1]["role"], "assistant")
        self.assertEqual(session.messages[-1]["content"], "완료: hi 가 출력되었습니다.")

    def test_auto_exec_off_shows_pending(self):
        self.server.responses = ["```bash\nls\n```"]
        session = self._session(auto_exec=False)
        events = list(session.run_turn("목록"))
        kinds = [e["type"] for e in events]
        self.assertIn("pending", kinds)
        self.assertEqual(self.runner.commands, [])
        pending = [e for e in events if e["type"] == "pending"][0]
        self.assertEqual(pending["commands"], ["ls"])

    def test_max_runs_limit(self):
        self.server.responses = ["```bash\necho a\n```"] * 6
        session = self._session(max_runs=3)
        events = list(session.run_turn("계속"))
        kinds = [e["type"] for e in events]
        self.assertEqual(self.runner.commands, ["echo a", "echo a", "echo a"])
        self.assertIn("limit", kinds)
        limit_event = [e for e in events if e["type"] == "limit"][0]
        self.assertEqual(limit_event["commands"], ["echo a"])

    def test_multiple_commands_in_one_reply(self):
        self.server.responses = ["```bash\npwd\n```\n```bash\nwhoami\n```", "끝"]
        session = self._session()
        list(session.run_turn("둘 다"))
        self.assertEqual(self.runner.commands, ["pwd", "whoami"])

    def test_manual_run_command(self):
        self.server.responses = ["실행했습니다.\n```bash\nls -al\n```"]
        session = self._session(auto_exec=False)
        events = list(session.run_command("df -h"))
        kinds = [e["type"] for e in events]
        self.assertEqual(self.runner.commands, ["df -h"])
        self.assertIn("pending", kinds)  # 후속 명령은 자동 실행하지 않음
        self.assertEqual(session.messages[-1]["role"], "assistant")

    def test_cancel_before_start(self):
        session = self._session()
        cancel = threading.Event()
        cancel.set()
        events = list(session.run_turn("아무거나", cancel))
        self.assertEqual(events[-1]["type"], "cancelled")

    def test_cancel_during_exec_stops_followup(self):
        self.server.responses = ["```bash\necho a\n```", "```bash\necho b\n```"]
        session = self._session()
        cancel = threading.Event()

        class CancellingRunner(FakeRunner):
            def run(self, command, timeout=None):
                self.commands.append(command)
                cancel.set()  # 첫 실행 직후 취소
                return ai_bar.CommandResult(0, "a\n", "", False, 0.0)

        session.runner = CancellingRunner()
        events = list(session.run_turn("계속", cancel))
        self.assertEqual(session.runner.commands, ["echo a"])
        self.assertEqual(events[-1]["type"], "cancelled")

    def test_history_trim_and_images(self):
        session = self._session(history_limit=4)
        for i in range(6):
            session.append_user(f"u{i}", images=["QUJD"])
            session.append_assistant(f"a{i}")
        self.assertLessEqual(len(session.messages), 4)
        self.assertEqual(session.messages[0]["role"], "user")
        session.append_user("마지막", images=["WkVG"])
        payload = session.payload_messages()
        self.assertEqual(payload[0]["role"], "system")
        self.assertEqual(payload[-1]["images"], ["WkVG"])
        for msg in payload[1:-1]:
            self.assertNotIn("images", msg)

    def test_error_event_on_server_error(self):
        self.server.responses = [(500, '{"error":"boom"}')]
        session = self._session()
        events = list(session.run_turn("x"))
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("boom", events[-1]["text"])

    def test_payload_uses_short_system_prompt(self):
        self.server.responses = ["짧은 답"]
        session = self._session()
        list(session.run_turn("안녕"))
        first = self.server.requests[0]["messages"][0]
        self.assertEqual(first["role"], "system")
        self.assertLess(ai_bar.estimate_tokens(first["content"]), 160)


# ---------------------------------------------------------------------------
# 셸 실행
# ---------------------------------------------------------------------------
class TestShellRunner(unittest.TestCase):
    def setUp(self):
        self.runner = ai_bar.ShellRunner(timeout=5)

    def test_echo(self):
        result = self.runner.run("echo hello-bar")
        self.assertEqual(result.exit_code, 0)
        self.assertIn("hello-bar", result.stdout)
        self.assertFalse(result.timed_out)

    def test_nonzero_exit(self):
        result = self.runner.run("echo oops >&2; exit 3")
        self.assertEqual(result.exit_code, 3)
        self.assertIn("oops", result.stderr)

    def test_command_not_found(self):
        result = self.runner.run("definitely-not-a-command-xyz")
        self.assertNotEqual(result.exit_code, 0)
        self.assertTrue(result.stderr)

    def test_timeout(self):
        result = self.runner.run("sleep 3", timeout=0.4)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.exit_code, -1)

    def test_empty(self):
        result = self.runner.run("   ")
        self.assertEqual(result.exit_code, 2)

    def test_stdin_is_not_inherited(self):
        result = self.runner.run("read x; echo done", timeout=3)
        self.assertFalse(result.timed_out)

    def test_to_model_text_truncates(self):
        result = ai_bar.CommandResult(0, "x" * 9000, "", False, 0.0)
        text = result.to_model_text("cat big")
        self.assertLess(len(text), ai_bar.MAX_MODEL_OUTPUT_CHARS + 100)
        self.assertIn("생략", text)


# ---------------------------------------------------------------------------
# GUI 스모크 (가짜 tkinter)
# ---------------------------------------------------------------------------
class TestGuiSmoke(unittest.TestCase):
    def setUp(self):
        self.server = MockOllama().start()
        self._orig_tk = (ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog)
        ai_bar.tk = fake_tk
        ai_bar.ttk = fake_tk.ttk
        ai_bar.tkfont = fake_tk.font
        ai_bar.filedialog = fake_tk
        # 실사용자 설정 파일을 건드리지 않도록 임시 경로로 격리
        self._cfg_env_before = os.environ.get("AI_BAR_CONFIG")
        handle, self._cfg_path = tempfile.mkstemp(suffix="-ai-bar.json")
        os.close(handle)
        os.unlink(self._cfg_path)
        os.environ["AI_BAR_CONFIG"] = self._cfg_path
        self.cfg = dict(ai_bar.DEFAULT_CONFIG)
        self.cfg["models"] = dict(ai_bar.DEFAULT_CONFIG["models"])
        self.cfg.update({"ollama_url": self.server.url, "model": "qwen2.5-coder:1.5b",
                         "auto_exec": False, "always_on_top": True})
        self.root = fake_tk.Tk()
        self.app = ai_bar.AIBarApp(self.root, self.cfg)

    def tearDown(self):
        self.server.stop()
        ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog = self._orig_tk
        if self._cfg_env_before is None:
            os.environ.pop("AI_BAR_CONFIG", None)
        else:
            os.environ["AI_BAR_CONFIG"] = self._cfg_env_before
        for suffix in ("", ".tmp"):
            try:
                os.unlink(self._cfg_path + suffix)
            except OSError:
                pass

    def _drain(self, timeout=5.0):
        """워커 스레드가 끝나고 큐가 빌 때까지 이벤트를 소비한다."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            self._drain_once()
            if not self.app.busy and self.app.events.empty():
                return
            time.sleep(0.02)

    def _drain_once(self):
        while True:
            try:
                self.app._handle(self.app.events.get_nowait())
            except __import__("queue").Empty:
                return

    def test_window_geometry_and_topmost(self):
        self.assertEqual(self.root._geometry, "380x1080+1540+0")
        self.assertTrue(self.root._over)
        self.assertTrue(self.cfg["always_on_top"])

    def test_model_labels(self):
        self.assertEqual(self.app.bottom_label.cget("text"), "🤖 ollama · qwen2.5-coder:1.5b")
        self.assertEqual(self.app.model_label.cget("text"), "qwen2.5-coder:1.5b")

    def test_provider_switch_updates_backend_and_label(self):
        self.app._set_provider("openai")
        self.assertIsInstance(self.app.session.client, ai_bar.OpenAIClient)
        self.assertEqual(self.app.session.model, "gpt-4o-mini")
        self.assertEqual(self.app.bottom_label.cget("text"), "🤖 openai · gpt-4o-mini")
        self.app._set_provider("anthropic")
        self.assertIsInstance(self.app.session.client, ai_bar.AnthropicClient)
        self.assertEqual(self.app.bottom_label.cget("text"),
                         "🤖 anthropic · claude-3-5-haiku-latest")
        self.app._set_provider("ollama")
        self.assertEqual(self.app.bottom_label.cget("text"), "🤖 ollama · qwen2.5-coder:1.5b")

    def test_model_menu_lists_providers(self):
        self.app._show_model_menu(["llama3.2:3b"], 10, 20)
        menu = [w for w in self.root.children if isinstance(w, fake_tk.Menu)][-1]
        labels = menu.labels()
        self.assertTrue(any("Ollama" in l for l in labels))
        self.assertTrue(any("OpenAI" in l for l in labels))
        self.assertTrue(any("Claude" in l for l in labels))
        self.assertIn("   llama3.2:3b", labels)

    def test_render_events(self):
        self.app._handle({"type": "user", "text": "디스크 확인"})
        self.app._handle({"type": "delta", "text": "확인"})
        self.app._handle({"type": "delta", "text": "합니다"})
        self.app._handle({"type": "done", "text": "확인합니다"})
        self.app._handle({"type": "pending", "commands": ["df -h"]})
        self.assertIn("디스크 확인", self.app.chat.buffer)
        self.assertIn("확인합니다", self.app.chat.buffer)
        self.assertEqual(len(self.app.chat.windows), 1)  # ▶ 실행 버튼 1개

    def test_exec_result_rendering(self):
        self.app._handle({"type": "exec_start", "command": "df -h"})
        self.app._handle({"type": "exec_done", "command": "df -h",
                          "result": ai_bar.CommandResult(0, "Filesystem 100G", "warn", False, 0.05)})
        self.assertIn("$ df -h", self.app.chat.buffer)
        self.assertIn("종료코드 0", self.app.chat.buffer)
        self.assertIn("Filesystem 100G", self.app.chat.buffer)
        self.assertIn("warn", self.app.chat.buffer)

    def test_attachment_chips(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "note.txt"
            p.write_text("attach me", encoding="utf-8")
            fake_tk.filedialog.next_path = str(p)
            self.app._on_attach()
        self.assertEqual(len(self.app.attachments), 1)
        self.assertEqual(len(self.app.chips.children), 1)
        self.assertTrue(self.app.chips.packed)
        self.app._remove_attachment(0)
        self.assertEqual(self.app.attachments, [])
        self.assertFalse(self.app.chips.packed)

    def test_send_flow_with_mock_server(self):
        self.server.responses = ["```bash\necho hi\n```"]
        self.app.input.insert("1.0", "인사해줘")
        self.app._on_send()
        self.assertTrue(self.app.busy)
        self._drain()
        self.assertIn("인사해줘", self.app.chat.buffer)
        self.assertIn("실행할 명령 1개", self.app.chat.buffer)
        self.assertFalse(self.app.busy)
        # 자동 실행 OFF → 아직 실행되지 않고 ▶ 실행 버튼 1개만 있어야 한다
        self.assertEqual(len(self.app.chat.windows), 1)
        self.assertNotIn("$ echo hi", self.app.chat.buffer)
        # 버튼을 누르면 실행되고 결과가 표시된다
        row = self.app.chat.windows[0]
        button = [c for c in row.children if isinstance(c, fake_tk.Button)][0]
        button.invoke()
        self._drain()
        self.assertIn("$ echo hi", self.app.chat.buffer)
        self.assertIn("종료코드 0", self.app.chat.buffer)
        self.assertIn("hi", self.app.chat.buffer)

    def test_manual_run_button_executes(self):
        self.app._run_manual("echo manual")
        self._drain()
        self.assertIn("$ echo manual", self.app.chat.buffer)
        self.assertIn("manual", self.app.chat.buffer)

    def test_model_menu_and_switch(self):
        self.app._show_model_menu(["llama3.2:3b", "qwen2.5-coder:1.5b"], 10, 20)
        menu = [w for w in self.root.children if isinstance(w, fake_tk.Menu)][-1]
        self.assertIn("● qwen2.5-coder:1.5b", menu.labels())
        menu.invoke_label("   llama3.2:3b")
        self.assertEqual(self.app.session.model, "llama3.2:3b")
        self.assertEqual(self.app.bottom_label.cget("text"), "🤖 ollama · llama3.2:3b")

    def test_settings_dialog_loads_models_and_saves(self):
        dialog = ai_bar.SettingsDialog(self.app)
        self.assertEqual(dialog.combo.get_values(), ["llama3.2:3b", "llava:7b", "qwen2.5-coder:1.5b"])
        self.assertIn("3개 모델", dialog.status.cget("text"))
        dialog.auto_var.set(True)
        dialog.model_var.set("llava:7b")
        dialog.runs_var.set("2")
        dialog.save()
        self.assertTrue(self.app.cfg["auto_exec"])
        self.assertEqual(self.app.session.model, "llava:7b")
        self.assertEqual(self.app.session.max_runs, 2)
        self.assertEqual(self.app.bottom_label.cget("text"), "🤖 ollama · llava:7b")

    def test_settings_dialog_provider_switch_to_openai(self):
        cloud = MockCloud(model_ids=["gpt-4o-mini"]).start()
        try:
            dialog = ai_bar.SettingsDialog(self.app)
            dialog.provider_var.set("openai")
            dialog._on_provider_change()
            self.assertTrue(dialog.frames["openai"].packed)
            self.assertFalse(dialog.frames["ollama"].packed)
            dialog.openai_url_var.set(cloud.url)
            dialog.openai_key_var.set("sk-test")
            dialog.model_var.set("gpt-4o-mini")
            dialog.refresh_models()
            self.assertEqual(dialog.combos["openai"].get_values(), ["gpt-4o-mini"])
            dialog.save()
            self.assertEqual(self.app.cfg["provider"], "openai")
            self.assertIsInstance(self.app.session.client, ai_bar.OpenAIClient)
            self.assertEqual(self.app.bottom_label.cget("text"), "🤖 openai · gpt-4o-mini")
        finally:
            cloud.stop()

    def test_settings_rejects_missing_api_key(self):
        dialog = ai_bar.SettingsDialog(self.app)
        dialog.provider_var.set("anthropic")
        dialog._on_provider_change()
        dialog.model_var.set("claude-3-5-haiku-latest")
        dialog.save()
        self.assertEqual(self.app.cfg["provider"], "ollama")  # 저장되지 않음
        self.assertIn("API 키", dialog.status.cget("text"))

    def test_new_chat_clears(self):
        self.app._handle({"type": "user", "text": "지워질 것"})
        self.app._on_new_chat()
        self.assertNotIn("지워질 것", self.app.chat.buffer)
        self.assertEqual(self.app.session.messages, [])

    def test_boot_autopicks_model(self):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": ""}})
        app = ai_bar.AIBarApp(fake_tk.Tk(), cfg)
        self._drain_app(app)
        self.assertEqual(ai_bar.active_model(app.cfg), "llama3.2:3b")
        self.assertEqual(app.bottom_label.cget("text"), "🤖 ollama · llama3.2:3b")

    def _drain_app(self, app, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            while True:
                try:
                    app._handle(app.events.get_nowait())
                except __import__("queue").Empty:
                    break
            if ai_bar.active_model(app.cfg):
                return
            time.sleep(0.02)


if __name__ == "__main__":
    unittest.main(verbosity=2)
