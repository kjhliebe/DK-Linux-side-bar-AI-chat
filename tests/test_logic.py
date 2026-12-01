# -*- coding: utf-8 -*-
"""ai_bar.py 논리 검증 + 헤드리스 GUI 스모크 테스트.

실행:  cd projects/linux-ai-bar && python3 -m unittest discover -s tests -v
"""

import base64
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


class FakeCapture:
    """ScreenCapture 대역 — 실제 화면 없이 성공/실패 응답만 돌려준다."""

    def __init__(self, ok=True, path="/tmp/ai-bar-shot.png", tool="scrot", error="화면 캡처 도구를 실행할 수 없습니다."):
        self.ok = ok
        self.path = path
        self.tool = tool
        self.error = error
        self.calls = 0
        self.paths = []

    def capture(self, path=None):
        self.calls += 1
        self.paths.append(path)
        if self.ok:
            return {"ok": True, "path": path or self.path, "tool": self.tool, "bytes": 3, "b64": "QUJD"}
        return {"ok": False, "error": self.error, "hint": ai_bar.CAPTURE_INSTALL_HINT}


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


class TestBorderlessConfig(unittest.TestCase):
    """1.1.1 — 오른쪽 끝 바 배치는 유지하면서 기본은 일반 창(키보드·한글 IME 입력 정상)."""

    def test_default_is_false(self):
        self.assertIs(ai_bar.DEFAULT_CONFIG["borderless"], False)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ai_bar.load_config(os.path.join(tmp, "none.json"))  # 설정 파일 없음 = 새 설치
            self.assertIs(cfg["borderless"], False)
            self.assertTrue(cfg["always_on_top"])
            self.assertEqual(cfg["width"], 380)

    def test_old_saved_true_is_migrated_once(self):
        """1.1.0 은 기본값 true 를 파일에 남겼다(고르는 UI 가 없었음) → 일반 창으로 옮긴다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text(json.dumps({"width": 380, "borderless": True, "model": "qwen2.5-coder:1.5b"}),
                                  encoding="utf-8")
            cfg = ai_bar.load_config(path)
            self.assertIs(cfg["borderless"], False)
            self.assertEqual(cfg["config_rev"], ai_bar.CONFIG_REV)
            self.assertIs(ai_bar.as_bool(ai_bar.load_config(path)["borderless"]), False)
            # 저장하면 마이그레이션 결과가 파일에 남는다
            self.assertTrue(ai_bar.save_config(cfg, path))
            on_disk = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertIs(on_disk["borderless"], False)
            self.assertEqual(on_disk["config_rev"], ai_bar.CONFIG_REV)

    def test_explicit_true_after_1_1_1_is_kept(self):
        """1.1.1 이후 직접 켠 borderless:true 는 마이그레이션이 건드리지 않는다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text(json.dumps({"borderless": True, "config_rev": ai_bar.CONFIG_REV}),
                                  encoding="utf-8")
            self.assertIs(ai_bar.load_config(path)["borderless"], True)

    def test_explicit_false_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            Path(path).write_text(json.dumps({"borderless": False}), encoding="utf-8")
            self.assertIs(ai_bar.load_config(path)["borderless"], False)

    def test_string_values_coerced(self):
        self.assertIs(ai_bar.normalize_config({"borderless": "true"})["borderless"], True)
        self.assertIs(ai_bar.normalize_config({"borderless": "false"})["borderless"], False)
        self.assertIs(ai_bar.normalize_config({"borderless": 0})["borderless"], False)
        self.assertIs(ai_bar.normalize_config({})["borderless"], False)

    def test_version_is_1_1_1(self):
        self.assertEqual(ai_bar.APP_VERSION, "1.1.1")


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
class TestGuiPromptBranch(unittest.TestCase):
    """🖥️ 화면 제어 토글에 따른 시스템 프롬프트 분기(핵심: OFF에서는 속도 유지)."""

    def test_off_returns_original_prompt_untouched(self):
        self.assertEqual(ai_bar.build_system_prompt(False), ai_bar.SYSTEM_PROMPT)
        self.assertEqual(ai_bar.build_system_prompt(False, (1920, 1080), 3), ai_bar.SYSTEM_PROMPT)
        self.assertLessEqual(ai_bar.estimate_tokens(ai_bar.build_system_prompt(False)), 150)

    def test_on_adds_three_short_lines(self):
        prompt = ai_bar.build_system_prompt(True, (1920, 1080), 2)
        self.assertTrue(prompt.startswith(ai_bar.SYSTEM_PROMPT))
        extra = prompt[len(ai_bar.SYSTEM_PROMPT):].strip().splitlines()
        self.assertEqual(len(extra), 3)
        self.assertIn("SCREENSHOT", prompt)
        self.assertIn("1920x1080", prompt)
        self.assertIn("xdotool", prompt)
        self.assertIn("wmctrl", prompt)
        self.assertLessEqual(ai_bar.estimate_tokens(prompt), 260)

    def test_unknown_size_and_shot_count(self):
        prompt = ai_bar.build_system_prompt(True)
        self.assertIn("알 수 없음", prompt)
        self.assertIn("턴당 2회", prompt)
        self.assertIn("턴당 3회", ai_bar.build_system_prompt(True, (800, 600), 3))
        self.assertIn("턴당 1회", ai_bar.build_system_prompt(True, (800, 600), 0))
        self.assertIn("턴당 2회", ai_bar.build_system_prompt(True, (800, 600), "broken"))

    def test_screen_size_text(self):
        self.assertEqual(ai_bar.screen_size_text((1366, 768)), "1366x768")
        self.assertEqual(ai_bar.screen_size_text([1920, 1080]), "1920x1080")
        self.assertEqual(ai_bar.screen_size_text(None), "알 수 없음")
        self.assertEqual(ai_bar.screen_size_text("bad"), "알 수 없음")


class TestScreenshotTag(unittest.TestCase):
    def test_detects_tag(self):
        self.assertTrue(ai_bar.wants_screenshot("[SCREENSHOT]"))
        self.assertTrue(ai_bar.wants_screenshot("화면 봅니다 [screenshot]"))
        self.assertTrue(ai_bar.wants_screenshot("보세요 [ SCREENSHOT ]"))
        self.assertFalse(ai_bar.wants_screenshot("[스크린샷]"))
        self.assertFalse(ai_bar.wants_screenshot(""))
        self.assertFalse(ai_bar.wants_screenshot(None))

    def test_count(self):
        self.assertEqual(ai_bar.count_screenshot_requests("[SCREENSHOT][SCREENSHOT]"), 2)
        self.assertEqual(ai_bar.count_screenshot_requests("없음"), 0)
        self.assertEqual(ai_bar.count_screenshot_requests(None), 0)

    def test_strip(self):
        self.assertEqual(ai_bar.strip_screenshot_tags("화면 봅니다 [SCREENSHOT]"), "화면 봅니다")
        self.assertEqual(ai_bar.strip_screenshot_tags("[SCREENSHOT]"), "")
        self.assertEqual(ai_bar.strip_screenshot_tags("그대로"), "그대로")

    def test_vision_model_hint(self):
        self.assertTrue(ai_bar.looks_like_vision_model("llava:7b"))
        self.assertTrue(ai_bar.looks_like_vision_model("gemma3:4b"))
        self.assertTrue(ai_bar.looks_like_vision_model("qwen2.5vl:3b"))
        self.assertTrue(ai_bar.looks_like_vision_model("gpt-4o-mini"))
        self.assertFalse(ai_bar.looks_like_vision_model("qwen2.5-coder:1.5b"))
        self.assertFalse(ai_bar.looks_like_vision_model("llama3.2:3b"))
        self.assertIsNone(ai_bar.looks_like_vision_model(""))
        self.assertIsNone(ai_bar.looks_like_vision_model("my-custom-model"))

    def test_tool_status(self):
        status = ai_bar.gui_tool_status(lambda name: "/usr/bin/" + name if name in ("scrot", "xdotool") else None)
        self.assertEqual(status["capture"], ["scrot"])
        self.assertTrue(status["xdotool"])
        self.assertFalse(status["wmctrl"])
        empty = ai_bar.gui_tool_status(lambda name: None)
        self.assertEqual(empty["capture"], [])
        self.assertFalse(empty["xdotool"])


class TestScreenCapture(unittest.TestCase):
    """캡처 도구 탐지·폴백·b64 변환 (실제 화면 없이 검증)."""

    PNG = b"\x89PNG\r\n\x1a\n-ai-bar-shot-"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _which(self, *names):
        return lambda name: (f"/usr/bin/{name}" if name in names else None)

    def _runner(self, succeed=("scrot",), png=None):
        calls = []
        data = png if png is not None else self.PNG

        def run(cmd):
            calls.append(list(cmd))
            if cmd[0] not in succeed:
                return 1, f"{cmd[0]}: cannot open display"
            Path(cmd[-1]).write_bytes(data)
            return 0, ""

        run.calls = calls
        return run

    def test_no_tools_returns_hint(self):
        capture = ai_bar.ScreenCapture(which=self._which(), out_dir=self.dir)
        result = capture.capture()
        self.assertFalse(result["ok"])
        self.assertIn("sudo apt install scrot", result["hint"])
        self.assertEqual(capture.tools(), [])

    def test_scrot_success(self):
        runner = self._runner(("scrot",))
        capture = ai_bar.ScreenCapture(runner=runner, which=self._which("scrot", "grim"), out_dir=self.dir)
        result = capture.capture()
        self.assertTrue(result["ok"])
        self.assertEqual(result["tool"], "scrot")
        self.assertEqual(result["b64"], ai_bar.base64.b64encode(self.PNG).decode())
        self.assertEqual(result["bytes"], len(self.PNG))
        self.assertTrue(Path(result["path"]).is_file())
        self.assertEqual(Path(result["path"]).parent, self.dir)
        self.assertEqual(runner.calls, [["scrot", "-o", result["path"]]])

    def test_falls_back_to_next_tool(self):
        runner = self._runner(("gnome-screenshot",))
        capture = ai_bar.ScreenCapture(
            runner=runner, which=self._which("scrot", "gnome-screenshot"), out_dir=self.dir
        )
        result = capture.capture()
        self.assertTrue(result["ok"])
        self.assertEqual(result["tool"], "gnome-screenshot")
        self.assertEqual([c[0] for c in runner.calls], ["scrot", "gnome-screenshot"])
        self.assertEqual(runner.calls[1][-1], result["path"])

    def test_all_tools_fail(self):
        runner = self._runner(())
        capture = ai_bar.ScreenCapture(runner=runner, which=self._which("scrot", "grim"), out_dir=self.dir)
        result = capture.capture()
        self.assertFalse(result["ok"])
        self.assertIn("scrot", result["error"])
        self.assertIn("grim", result["error"])
        self.assertIn("sudo apt install scrot", result["hint"])

    def test_empty_file_counts_as_failure(self):
        capture = ai_bar.ScreenCapture(
            runner=self._runner(("scrot",), png=b""), which=self._which("scrot"), out_dir=self.dir
        )
        self.assertFalse(capture.capture()["ok"])

    def test_explicit_path_and_command_for(self):
        capture = ai_bar.ScreenCapture(runner=self._runner(("import",)), which=self._which("import"), out_dir=self.dir)
        target = str(self.dir / "manual.png")
        self.assertEqual(capture.command_for("import", target), ["import", "-window", "root", target])
        self.assertEqual(capture.command_for("grim", target), ["grim", target])
        self.assertEqual(capture.command_for("scrot", target), ["scrot", "-o", target])
        result = capture.capture(target)
        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], target)
        with self.assertRaises(ValueError):
            capture.command_for("nope", target)


class TestSessionGuiControl(unittest.TestCase):
    """[SCREENSHOT] → 캡처 → 다음 턴 images 첨부 흐름과 턴당 제한/중지."""

    def setUp(self):
        self.server = MockOllama().start()
        self.client = ai_bar.OllamaClient(self.server.url, timeout=10)
        self.runner = FakeRunner()

    def tearDown(self):
        self.server.stop()

    def _session(self, capture=None, **kw):
        params = dict(model="qwen2.5-coder:1.5b", auto_exec=False, max_runs=3, history_limit=8,
                      options={"num_ctx": 2048, "num_predict": 200},
                      gui_control=True, screen_size=(1920, 1080),
                      capture=capture or FakeCapture(), max_screenshots=2)
        params.update(kw)
        return ai_bar.Session(self.client, self.runner, **params)

    def test_prompt_off_keeps_light_prompt(self):
        self.server.responses = ["짧은 답"]
        session = self._session(gui_control=False)
        list(session.run_turn("안녕"))
        system = self.server.requests[0]["messages"][0]["content"]
        self.assertEqual(system, ai_bar.SYSTEM_PROMPT)
        self.assertLessEqual(ai_bar.estimate_tokens(system), 150)

    def test_prompt_on_has_gui_hints_and_resolution(self):
        self.server.responses = ["짧은 답"]
        session = self._session()
        list(session.run_turn("안녕"))
        system = self.server.requests[0]["messages"][0]["content"]
        self.assertIn("[SCREENSHOT]", system)
        self.assertIn("1920x1080", system)
        self.assertIn("xdotool", system)

    def test_screenshot_request_captures_and_attaches(self):
        self.server.responses = [
            "화면을 봅니다. [SCREENSHOT]",
            "버튼이 보입니다.\n```bash\nxdotool mousemove 10 20 click 1\n```",
        ]
        capture = FakeCapture()
        session = self._session(capture=capture)
        events = list(session.run_turn("그 버튼 눌러줘"))
        kinds = [e["type"] for e in events]
        self.assertIn("screenshot_start", kinds)
        self.assertIn("screenshot_done", kinds)
        self.assertIn("pending", kinds)
        self.assertEqual(capture.calls, 1)
        # 두 번째 요청에 캡처 이미지가 images 로 들어가야 한다
        second = self.server.requests[1]["messages"]
        attached = [m for m in second if m.get("images")]
        self.assertEqual(len(attached), 1)
        self.assertEqual(attached[0]["images"], ["QUJD"])
        self.assertIn("화면 캡처", attached[0]["content"])

    def test_screenshot_only_reply_stops_after_capture_when_no_followup(self):
        self.server.responses = ["[SCREENSHOT]", "화면에 터미널이 보입니다."]
        capture = FakeCapture()
        session = self._session(capture=capture)
        events = list(session.run_turn("뭐 보여?"))
        self.assertEqual(capture.calls, 1)
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(session.messages[-1]["content"], "화면에 터미널이 보입니다.")

    def test_screenshot_limit_per_turn(self):
        self.server.responses = ["[SCREENSHOT]"] * 6
        capture = FakeCapture()
        session = self._session(capture=capture, auto_exec=True, max_screenshots=2)
        events = list(session.run_turn("계속 봐"))
        kinds = [e["type"] for e in events]
        self.assertEqual(capture.calls, 2)
        self.assertIn("screenshot_limit", kinds)

    def test_zero_limit_blocks_capture(self):
        self.server.responses = ["[SCREENSHOT]"]
        capture = FakeCapture()
        session = self._session(capture=capture, max_screenshots=0)
        events = list(session.run_turn("봐"))
        self.assertEqual(capture.calls, 0)
        self.assertIn("screenshot_limit", [e["type"] for e in events])

    def test_gui_off_ignores_screenshot_tag(self):
        self.server.responses = ["[SCREENSHOT]"]
        capture = FakeCapture()
        session = self._session(capture=capture, gui_control=False)
        events = list(session.run_turn("봐"))
        self.assertEqual(capture.calls, 0)
        self.assertIn("note", [e["type"] for e in events])
        self.assertFalse(any(m.get("images") for m in session.messages))

    def test_capture_failure_feeds_hint_and_continues(self):
        self.server.responses = ["[SCREENSHOT]", "화면을 볼 수 없어 확인이 필요합니다."]
        capture = FakeCapture(ok=False)
        session = self._session(capture=capture)
        events = list(session.run_turn("봐"))
        kinds = [e["type"] for e in events]
        self.assertIn("screenshot_failed", kinds)
        failed = [e for e in events if e["type"] == "screenshot_failed"][0]
        self.assertIn("sudo apt install scrot", failed["hint"])
        self.assertEqual(capture.calls, 1)
        self.assertEqual(events[-1]["type"], "done")
        sent = [m["content"] for m in self.server.requests[1]["messages"] if m["role"] == "user"]
        self.assertTrue(any("화면 캡처 실패" in text for text in sent))

    def test_cancel_stops_before_capture(self):
        self.server.responses = ["[SCREENSHOT]"]
        capture = FakeCapture()
        session = self._session(capture=capture)
        cancel = threading.Event()

        class CancelAfterFirstChunk:
            def __init__(self, base, event):
                self.base = base
                self.event = event

            def chat_stream(self, model, messages, options=None, cancel=None):
                for piece in self.base.chat_stream(model, messages, options=options, cancel=cancel):
                    yield piece
                    self.event.set()

        session.client = CancelAfterFirstChunk(self.client, cancel)
        events = list(session.run_turn("봐", cancel))
        self.assertEqual(capture.calls, 0)
        self.assertEqual(events[-1]["type"], "cancelled")

    def test_no_capture_object_reports_failure(self):
        self.server.responses = ["[SCREENSHOT]"]
        session = self._session()
        session.capture = None
        events = list(session.run_turn("봐"))
        failed = [e for e in events if e["type"] == "screenshot_failed"]
        self.assertTrue(failed)
        self.assertIn("sudo apt install scrot", failed[0]["hint"])

    def test_manual_run_allows_one_screenshot(self):
        self.server.responses = ["[SCREENSHOT]", "끝"]
        capture = FakeCapture()
        session = self._session(capture=capture)
        list(session.run_command("ls"))
        self.assertEqual(capture.calls, 1)


class TestGuiConfig(unittest.TestCase):
    def test_defaults(self):
        self.assertFalse(ai_bar.DEFAULT_CONFIG["gui_control"])
        self.assertEqual(ai_bar.DEFAULT_CONFIG["max_screenshots"], 2)

    def test_bool_coercion_and_shot_normalization(self):
        self.assertTrue(ai_bar.normalize_config({"gui_control": "true"})["gui_control"])
        self.assertFalse(ai_bar.normalize_config({"gui_control": "false"})["gui_control"])
        self.assertFalse(ai_bar.normalize_config({"gui_control": 0})["gui_control"])
        self.assertEqual(ai_bar.normalize_config({"max_screenshots": "5"})["max_screenshots"], 5)
        self.assertEqual(ai_bar.normalize_config({"max_screenshots": "x"})["max_screenshots"], 2)
        self.assertEqual(ai_bar.normalize_config({"max_screenshots": -3})["max_screenshots"], 0)

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            cfg = ai_bar.normalize_config({"gui_control": True, "max_screenshots": 3})
            ai_bar.save_config(cfg, path)
            again = ai_bar.load_config(path)
            self.assertTrue(again["gui_control"])
            self.assertEqual(again["max_screenshots"], 3)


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
        self.assertFalse(self.root._over)  # 1.1.1: 기본은 일반 창
        self.assertTrue(self.cfg["always_on_top"])

    def test_borderless_true_still_applies_overrideredirect_and_focus(self):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg["models"] = dict(ai_bar.DEFAULT_CONFIG["models"])
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                    "borderless": True})
        root = fake_tk.Tk()
        app = ai_bar.AIBarApp(root, cfg)
        self.assertTrue(root._over)
        self.assertEqual(root._geometry, "380x1080+1540+0")
        # 제목표시줄 없는 창은 뜬 뒤 입력창에 포커스를 한 번 더 준다
        self.assertTrue(any(call[1] == app._focus_input for call in root._after))

    def test_click_on_input_and_window_forces_focus(self):
        self.assertFalse(any(call[1] == self.app._focus_input for call in self.root._after))
        before_root = self.root.focus_forced
        before_input = self.app.input.focus_calls
        self.app.input.event_generate("<Button-1>", x=10, y=10)
        self.assertGreater(self.root.focus_forced, before_root)
        self.assertGreater(self.app.input.focus_calls, before_input)
        # 창 안 다른 곳(투명 없는 바탕)을 눌러도 창 포커스와 입력창 커서를 준다
        root_before = self.root.focus_forced
        input_before = self.app.input.focus_calls
        self.root.event_generate("<Button-1>", x=5, y=5)
        self.assertGreater(self.root.focus_forced, root_before)
        self.assertGreater(self.app.input.focus_calls, input_before)
        # 클릭 포커스는 기본 동작을 막지 않는다(add="+" 로 함께 묶임)
        self.assertIn("<Button-1>", self.app.input._binds)
        self.assertIn("<Button-1>", self.root._binds)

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

    def test_settings_dialog_focus_on_open_and_click(self):
        dialog = ai_bar.SettingsDialog(self.app)
        self.assertGreaterEqual(dialog.win.focus_forced, 1)  # 열자마자 입력 가능
        before = dialog.win.focus_forced
        dialog.win.event_generate("<Button-1>", x=10, y=10)
        self.assertGreater(dialog.win.focus_forced, before)
        self.assertIn("<Button-1>", dialog.win._binds)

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

    # --- 1.1.0 GUI 화면 제어: 📷 버튼 · 🖥️ 토글 · [SCREENSHOT] 이벤트 ------
    PNG_1x1 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
               "hKmMIQAAAABJRU5ErkJggg==")

    def _fake_screen(self, tmp, ok=True, name="screen.png"):
        """진짜 1x1 PNG 파일을 만들고 그 경로를 돌려주는 ScreenCapture 대역."""
        path = Path(tmp) / name
        if ok:
            path.write_bytes(base64.b64decode(self.PNG_1x1))
        return FakeCapture(ok=ok, path=str(path))

    def test_screenshot_button_attaches_current_screen(self):
        with tempfile.TemporaryDirectory() as tmp:
            capture = self._fake_screen(tmp)
            self.app.capture = capture
            self.app.shot_btn.invoke()
        self.assertEqual(capture.calls, 1)
        self.assertEqual(len(self.app.attachments), 1)
        self.assertEqual(self.app.attachments[0]["kind"], "image")
        self.assertTrue(self.app.attachments[0]["b64"])
        self.assertEqual(len(self.app.chips.children), 1)
        self.assertTrue(self.app.chips.packed)
        self.assertIn("현재 화면을 첨부했습니다", self.app.chat.buffer)
        self.assertIn("scrot", self.app.chat.buffer)
        self.assertTrue(self.app.status_label.cget("text").startswith("📷"))

    def test_screenshot_button_attachment_goes_out_with_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.app.capture = self._fake_screen(tmp)
            self.app.shot_btn.invoke()
        self.server.responses = ["화면을 받았습니다."]
        self.app.input.insert("1.0", "이 화면 설명해줘")
        self.app._on_send()
        self._drain()
        self.assertIn("화면을 받았습니다.", self.app.chat.buffer)
        self.assertEqual(self.app.attachments, [])
        sent = self.server.requests[0]["messages"]
        attached = [m for m in sent if m.get("images")]
        self.assertEqual(len(attached), 1)
        self.assertIn("이 화면 설명해줘", attached[0]["content"])

    def test_screenshot_button_skips_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            capture = self._fake_screen(tmp)
            self.app.capture = capture
            self.app.shot_btn.invoke()
            self.app.shot_btn.invoke()
        self.assertEqual(capture.calls, 2)
        self.assertEqual(len(self.app.attachments), 1)
        self.assertIn("이미 첨부된 화면", self.app.chat.buffer)

    def test_screenshot_button_failure_shows_install_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.app.capture = self._fake_screen(tmp, ok=False)
            self.app.shot_btn.invoke()
        self.assertEqual(self.app.attachments, [])
        self.assertIn("화면 캡처 실패", self.app.chat.buffer)
        self.assertIn("sudo apt install scrot", self.app.chat.buffer)
        self.assertEqual(self.app.status_label.cget("text"), "대기")

    def test_screenshot_button_respects_attachment_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            capture = self._fake_screen(tmp)
            self.app.capture = capture
            self.app.attachments = [{"path": f"dummy{i}"} for i in range(ai_bar.MAX_ATTACHMENTS)]
            self.app.shot_btn.invoke()
        self.assertEqual(capture.calls, 0)
        self.assertIn(f"최대 {ai_bar.MAX_ATTACHMENTS}개", self.app.chat.buffer)

    def test_gui_toggle_on_off_changes_prompt_and_config(self):
        self.assertFalse(self.app.session.gui_control)
        self.app.gui_check.invoke()  # OFF → ON
        self.assertTrue(self.app.cfg["gui_control"])
        self.assertTrue(self.app.session.gui_control)
        self.assertTrue(self.app.gui_var.get())
        self.assertIn("화면 제어 ON", self.app.chat.buffer)
        prompt = self.app.session.system_prompt()
        self.assertIn("[SCREENSHOT]", prompt)
        self.assertIn("1920x1080", prompt)
        self.assertIn("xdotool", prompt)
        self.assertTrue(ai_bar.load_config(self._cfg_path)["gui_control"])
        self.app.gui_check.invoke()  # ON → OFF
        self.assertFalse(self.app.cfg["gui_control"])
        self.assertFalse(self.app.session.gui_control)
        self.assertEqual(self.app.session.system_prompt(), ai_bar.SYSTEM_PROMPT)
        self.assertIn("화면 제어 OFF", self.app.chat.buffer)
        self.assertFalse(ai_bar.load_config(self._cfg_path)["gui_control"])

    def test_gui_toggle_reports_capture_tool_status(self):
        self.app.gui_check.invoke()
        buffer = self.app.chat.buffer
        self.assertIn("캡처", buffer)
        self.assertIn("xdotool", buffer)

    def test_screenshot_events_render(self):
        self.app._handle({"type": "screenshot_start"})
        self.assertIn("화면 캡처 중", self.app.chat.buffer)
        self.app._handle({"type": "screenshot_done", "path": "/tmp/a.png", "tool": "scrot"})
        self.assertIn("화면을 모델에 전달했습니다", self.app.chat.buffer)
        self.assertIn("scrot", self.app.chat.buffer)
        self.app._handle({"type": "screenshot_failed", "text": "도구 없음",
                          "hint": ai_bar.CAPTURE_INSTALL_HINT})
        self.assertIn("화면 캡처 실패: 도구 없음", self.app.chat.buffer)
        self.assertIn("sudo apt install scrot", self.app.chat.buffer)
        self.app._handle({"type": "screenshot_limit"})
        self.assertIn("한도", self.app.chat.buffer)
        self.assertFalse(self.app.busy)

    def test_send_flow_with_screenshot_request(self):
        self.app.gui_check.invoke()  # 화면 제어 ON
        with tempfile.TemporaryDirectory() as tmp:
            self.app.capture = self._fake_screen(tmp)
            self.app.session.capture = self.app.capture
            self.server.responses = ["[SCREENSHOT]", "화면에 터미널 창이 보입니다."]
            self.app.input.insert("1.0", "뭐가 보여?")
            self.app._on_send()
            self.assertTrue(self.app.busy)
            self._drain()
        self.assertIn("화면 캡처 중", self.app.chat.buffer)
        self.assertIn("화면을 모델에 전달했습니다", self.app.chat.buffer)
        self.assertIn("화면에 터미널 창이 보입니다.", self.app.chat.buffer)
        second = self.server.requests[1]["messages"]
        attached = [m for m in second if m.get("images")]
        self.assertEqual(len(attached), 1)
        self.assertIn("화면 캡처", attached[0]["content"])
        self.assertFalse(self.app.busy)

    def test_settings_dialog_saves_gui_checkbox(self):
        dialog = ai_bar.SettingsDialog(self.app)
        self.assertFalse(dialog.gui_var.get())
        self.assertIn("sudo apt install xdotool scrot wmctrl", dialog.gui_hint.cget("text"))
        dialog.gui_var.set(True)
        dialog.save()
        self.assertTrue(self.app.cfg["gui_control"])
        self.assertTrue(self.app.session.gui_control)
        self.assertTrue(self.app.gui_var.get())
        self.assertIn("[SCREENSHOT]", self.app.session.system_prompt())
        self.assertTrue(ai_bar.load_config(self._cfg_path)["gui_control"])
        again = ai_bar.SettingsDialog(self.app)  # 다시 열면 체크 상태 유지
        self.assertTrue(again.gui_var.get())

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
