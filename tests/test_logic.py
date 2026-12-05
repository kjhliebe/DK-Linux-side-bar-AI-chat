# -*- coding: utf-8 -*-
"""ai_bar.py 논리 검증 + 헤드리스 GUI 스모크 테스트.

실행:  cd projects/linux-ai-bar && python3 -m unittest discover -s tests -v
"""

import ast
import base64
import json
import os
import shutil
import stat
import subprocess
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
import tk_api_check  # noqa: E402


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
        elif self.path == "/api/ps":
            self.server.ps_calls += 1
            body = {"models": [{"name": name, "model": name} for name in self.server.ps]}
            self._send(200, json.dumps(body).encode())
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
        if self.server.delay_first:
            # 모델을 메모리에 올리는 동안처럼 첫 응답을 늦춘다
            time.sleep(self.server.delay_first)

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
    def __init__(self, tags=None, responses=None, ps=None, delay_first=0.0):
        super().__init__(("127.0.0.1", 0), MockHandler)
        self.tags = tags if tags is not None else TAGS_PAYLOAD
        self.responses = list(responses or [])
        self.ps = list(ps or [])
        self.delay_first = float(delay_first or 0.0)
        self.requests = []
        self.call_count = 0
        self.ps_calls = 0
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

    def test_version_is_1_2_3(self):
        self.assertEqual(ai_bar.APP_VERSION, "1.2.3")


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
        copy_rows = [row for row, _button in self.app._copy_rows]
        run_rows = [w for w in self.app.chat.windows if w not in copy_rows]
        self.assertEqual(len(run_rows), 1)              # ▶ 실행 버튼 1개
        self.assertEqual(len(copy_rows), 1)             # 답변 아래 복사 아이콘 1개(1.2.3)

    def test_exec_result_rendering(self):
        self.app._handle({"type": "exec_start", "command": "df -h"})
        self.app._handle({"type": "exec_done", "command": "df -h",
                          "result": ai_bar.CommandResult(0, "Filesystem 100G", "warn", False, 0.05)})
        self.assertIn("$ df -h", self.app.command_texts())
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
        self.assertTrue(self.app.chips.winfo_manager())
        self.app._remove_attachment(0)
        self.assertEqual(self.app.attachments, [])
        self.assertFalse(self.app.chips.winfo_manager())

    def test_send_flow_with_mock_server(self):
        self.server.responses = ["```bash\necho hi\n```"]
        self.app.input.insert("1.0", "인사해줘")
        self.app._on_send()
        self.assertTrue(self.app.busy)
        self._drain()
        self.assertIn("인사해줘", self.app.chat.buffer)
        self.assertIn("실행할 명령 1개", self.app.chat.buffer)
        self.assertFalse(self.app.busy)
        # 자동 실행 OFF → 아직 실행되지 않고 ▶ 실행 버튼 1개만 있어야 한다(복사 아이콘 줄은 별개)
        run_rows = [w for w in self.app.chat.windows
                    if any(isinstance(c, fake_tk.Button) for c in w.children)]
        self.assertEqual(len(run_rows), 1)
        self.assertEqual(len(self.app._copy_rows), 1)   # 답변 아래 복사 아이콘
        self.assertNotIn("$ echo hi", self.app.chat.buffer)
        # 버튼을 누르면 실행되고 결과가 표시된다
        row = run_rows[0]
        button = [c for c in row.children if isinstance(c, fake_tk.Button)][0]
        button.invoke()
        self._drain()
        self.assertIn("$ echo hi", self.app.command_texts())
        self.assertIn("종료코드 0", self.app.chat.buffer)
        self.assertIn("hi", self.app.chat.buffer)

    def test_manual_run_button_executes(self):
        self.app._run_manual("echo manual")
        self._drain()
        self.assertIn("$ echo manual", self.app.command_texts())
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
            self.assertTrue(dialog.frames["openai"].winfo_manager())
            self.assertFalse(dialog.frames["ollama"].winfo_manager())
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
        self.assertTrue(self.app.chips.winfo_manager())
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


# ---------------------------------------------------------------------------
# 1.2.0 — 다국어 (i18n: ko / en / ja / zh)
# ---------------------------------------------------------------------------
class TestI18n(unittest.TestCase):
    def tearDown(self):
        ai_bar.set_language("ko")

    def test_every_key_has_all_four_languages(self):
        self.assertEqual(list(ai_bar.LANGUAGES), ["ko", "en", "ja", "zh"])
        for key, entry in ai_bar.TEXT.items():
            self.assertIsInstance(entry, dict, key)
            for code in ai_bar.LANGUAGES:
                self.assertIn(code, entry, key)
                self.assertTrue(str(entry[code]).strip(), key)

    def test_default_language_is_korean(self):
        self.assertEqual(ai_bar.DEFAULT_CONFIG["language"], "ko")
        self.assertEqual(ai_bar.normalize_config({})["language"], "ko")
        self.assertEqual(ai_bar.normalize_config({"language": "klingon"})["language"], "ko")

    def test_switch_language_changes_text(self):
        texts = {}
        for code in ai_bar.LANGUAGES:
            ai_bar.set_language(code)
            texts[code] = ai_bar.tr("button.send")
        self.assertEqual(texts["ko"], "전송 ⏎")
        self.assertEqual(texts["en"], "Send ⏎")
        self.assertEqual(texts["ja"], "送信 ⏎")
        self.assertEqual(texts["zh"], "发送 ⏎")
        self.assertEqual(len(set(texts.values())), 4)
        self.assertEqual(ai_bar.get_language(), "zh")

    def test_format_kwargs(self):
        ai_bar.set_language("en")
        text = ai_bar.tr("note.pending", count=2)
        self.assertIn("2", text)
        self.assertIn("auto-run", text)

    def test_unknown_key_returns_key(self):
        self.assertEqual(ai_bar.tr("no.such.key"), "no.such.key")

    def test_language_from_value(self):
        self.assertEqual(ai_bar.language_from_value("en"), "en")
        self.assertEqual(ai_bar.language_from_value("English (en)"), "en")
        self.assertEqual(ai_bar.language_from_value("日本語 (ja)"), "ja")
        self.assertEqual(ai_bar.language_from_value("中文 (zh)"), "zh")
        self.assertEqual(ai_bar.language_from_value("xx"), "ko")
        self.assertEqual(ai_bar.language_from_value(None), "ko")
        self.assertEqual(ai_bar.language_label("ja"), "日本語 (ja)")

    def test_config_roundtrip_keeps_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            cfg = ai_bar.normalize_config({"language": "ja"})
            self.assertTrue(ai_bar.save_config(cfg, path))
            self.assertEqual(ai_bar.load_config(path)["language"], "ja")

    def test_backend_messages_follow_language(self):
        ai_bar.set_language("en")
        self.assertIn("Choose a model", ai_bar.tr("note.need_model"))
        error = ai_bar._explain_error("model 'x' not found")
        self.assertIn("ollama list", error)
        self.assertIn("ollama pull", error)
        self.assertNotIn("모델", error)


# ---------------------------------------------------------------------------
# 1.2.0 — 모델 로드 진행률 (실측 % · /api/ps · 부드러운 워밍업 곡선)
# ---------------------------------------------------------------------------
class TestWarmupTracker(unittest.TestCase):
    def tearDown(self):
        ai_bar.set_language("ko")

    def test_starts_at_zero_and_stays_under_ceiling(self):
        tracker = ai_bar.WarmupTracker(loaded=False, load_seconds=3.0)
        self.assertEqual(tracker.percent(0), 0)
        values = [tracker.percent(s) for s in (0.2, 0.5, 1, 2, 4, 8, 20, 600)]
        self.assertEqual(values, sorted(values))
        self.assertLess(values[-1], 96)
        self.assertGreater(values[4], 50)  # 4초쯤이면 절반을 넘는다

    def test_loaded_model_reaches_progress_faster(self):
        loaded = ai_bar.WarmupTracker(loaded=True, load_seconds=6.0, ready_seconds=0.8)
        loading = ai_bar.WarmupTracker(loaded=False, load_seconds=6.0, ready_seconds=0.8)
        self.assertGreater(loaded.percent(1.0), loading.percent(1.0))

    def test_real_percent_wins_and_never_goes_back(self):
        tracker = ai_bar.WarmupTracker(loaded=False)
        tracker.feed(12)
        self.assertEqual(tracker.percent(0.1), 12)
        self.assertEqual(tracker.stage(), "pull")
        tracker.feed(80)
        self.assertEqual(tracker.percent(0.1), 80)
        tracker.feed(40)
        self.assertEqual(tracker.percent(0.1), 80)
        self.assertIn("80%", tracker.label(0.1))

    def test_stages(self):
        self.assertEqual(ai_bar.WarmupTracker(loaded=False).stage(), "load")
        self.assertEqual(ai_bar.WarmupTracker(loaded=True).stage(), "ready")
        self.assertEqual(ai_bar.WarmupTracker(loaded=None).stage(), "wait")

    def test_label_has_percent_and_seconds(self):
        tracker = ai_bar.WarmupTracker(loaded=False, load_seconds=3.0)
        text = tracker.label(4.0)
        self.assertIn("%", text)
        self.assertIn("(4s)", text)
        self.assertIn("불러오는 중", text)
        ai_bar.set_language("en")
        self.assertIn("Loading model", tracker.label(4.0))

    def test_done_event_is_hundred(self):
        event = ai_bar.WarmupTracker.done_event(1.5)
        self.assertEqual(event["type"], "progress")
        self.assertEqual(event["percent"], 100)
        self.assertEqual(event["stage"], "done")

    def test_event_shape(self):
        tracker = ai_bar.WarmupTracker(loaded=False)
        event = tracker.event()
        self.assertEqual(event["type"], "progress")
        self.assertIn(event["stage"], ("load", "ready", "wait", "pull"))
        self.assertGreaterEqual(event["elapsed"], 0)


class TestOllamaPs(unittest.TestCase):
    def test_parse_ps_payload(self):
        payload = {"models": [{"name": "llama3.2:3b"}, {"model": "qwen2.5-coder:1.5b"}, {}, "x"]}
        self.assertEqual(ai_bar.parse_ps_payload(payload),
                         ["llama3.2:3b", "qwen2.5-coder:1.5b"])
        self.assertEqual(ai_bar.parse_ps_payload(None), [])
        self.assertEqual(ai_bar.parse_ps_payload({"models": "nope"}), [])

    def test_model_name_matches_ignores_latest_tag(self):
        self.assertTrue(ai_bar.model_name_matches("llama3.2", "llama3.2:latest"))
        self.assertTrue(ai_bar.model_name_matches("qwen2.5-coder:1.5b", "qwen2.5-coder:1.5b"))
        self.assertFalse(ai_bar.model_name_matches("llama3.2:3b", "qwen2.5-coder:1.5b"))
        self.assertFalse(ai_bar.model_name_matches("", "x"))

    def test_stream_progress_percent(self):
        self.assertEqual(ai_bar.stream_progress_percent({"completed": 5, "total": 10}), 50.0)
        self.assertIsNone(ai_bar.stream_progress_percent({"completed": 5}))
        self.assertIsNone(ai_bar.stream_progress_percent({"total": 0, "completed": 1}))
        self.assertIsNone(ai_bar.stream_progress_percent(None))

    def test_is_model_loaded(self):
        server = MockOllama(ps=["qwen2.5-coder:1.5b"]).start()
        try:
            client = ai_bar.OllamaClient(server.url, timeout=5)
            self.assertIs(client.is_model_loaded("qwen2.5-coder:1.5b"), True)
            self.assertIs(client.is_model_loaded("llama3.2:3b"), False)
            self.assertIs(client.is_model_loaded(""), None)
            self.assertGreaterEqual(server.ps_calls, 2)
        finally:
            server.stop()

    def test_is_model_loaded_unknown_when_server_down(self):
        client = ai_bar.OllamaClient("http://127.0.0.1:1", timeout=1)
        self.assertIsNone(client.is_model_loaded("llama3.2:3b"))


class TestSessionProgress(unittest.TestCase):
    def tearDown(self):
        ai_bar.set_language("ko")

    def _session(self, server, **kw):
        params = dict(model="qwen2.5-coder:1.5b", auto_exec=True, max_runs=3, options={},
                      progress_interval=0.05, warmup_load_seconds=0.3, warmup_ready_seconds=0.2)
        params.update(kw)
        client = ai_bar.OllamaClient(server.url, timeout=10)
        return ai_bar.Session(client, FakeRunner(), **params)

    def test_progress_events_before_first_token(self):
        server = MockOllama(responses=["모델 준비 완료"], ps=[], delay_first=0.4).start()
        try:
            session = self._session(server)
            events = list(session.run_turn("안녕"))
        finally:
            server.stop()
        kinds = [event["type"] for event in events]
        progress = [event for event in events if event["type"] == "progress"]
        self.assertGreaterEqual(len(progress), 2)
        self.assertEqual(progress[-1]["percent"], 100)
        self.assertEqual(progress[-1]["stage"], "done")
        waiting = [event for event in progress if event["stage"] != "done"]
        self.assertTrue(waiting)
        self.assertEqual(waiting[0]["stage"], "load")  # /api/ps 가 비었으니 로딩 중
        percents = [event["percent"] for event in waiting]
        self.assertEqual(percents, sorted(percents))
        self.assertLess(percents[-1], 100)
        self.assertIn("%", waiting[0]["text"])
        first_delta = kinds.index("delta")
        self.assertEqual(kinds[first_delta - 1], "progress")
        self.assertEqual(events[first_delta - 1]["percent"], 100)
        self.assertEqual(kinds[-1], "done")
        self.assertIn("모델 준비 완료", "".join(e["text"] for e in events if e["type"] == "delta"))

    def test_loaded_model_shows_ready_stage(self):
        server = MockOllama(responses=["응답"], ps=["qwen2.5-coder:1.5b"], delay_first=0.3).start()
        try:
            session = self._session(server)
            events = list(session.run_turn("안녕"))
        finally:
            server.stop()
        stages = {event["stage"] for event in events
                  if event["type"] == "progress" and event["stage"] != "done"}
        self.assertEqual(stages, {"ready"})

    def test_warm_check_override_wins(self):
        server = MockOllama(responses=["응답"], ps=[], delay_first=0.25).start()
        try:
            session = self._session(server, warm_check=lambda: True)
            events = list(session.run_turn("안녕"))
        finally:
            server.stop()
        stages = {event["stage"] for event in events
                  if event["type"] == "progress" and event["stage"] != "done"}
        self.assertEqual(stages, {"ready"})
        self.assertEqual(server.ps_calls, 0)  # 직접 정한 값을 쓰면 /api/ps 를 묻지 않는다

    def test_fast_reply_has_no_progress_noise(self):
        server = MockOllama(responses=["빠른 응답"]).start()
        try:
            session = self._session(server)
            events = list(session.run_turn("안녕"))
        finally:
            server.stop()
        self.assertFalse([e for e in events if e["type"] == "progress"])

    def test_stream_progress_feed_reaches_tracker(self):
        tracker = ai_bar.WarmupTracker(loaded=False)
        tracker.feed(ai_bar.stream_progress_percent({"completed": 3, "total": 4}))
        self.assertEqual(tracker.percent(), 75)

    def test_second_turn_reuses_loaded_model_hint(self):
        server = MockOllama(responses=["첫 응답", "둘째 응답"], ps=[], delay_first=0.25).start()
        try:
            session = self._session(server)
            list(session.run_turn("하나"))
            after_first = server.ps_calls
            events = list(session.run_turn("둘"))
        finally:
            server.stop()
        self.assertEqual(server.ps_calls, after_first)  # 두 번째 턴은 묻지 않는다
        stages = {event["stage"] for event in events
                  if event["type"] == "progress" and event["stage"] != "done"}
        self.assertEqual(stages, {"ready"})


# ---------------------------------------------------------------------------
# 1.2.0 — 서랍(자동 숨김) 상태 기계
# ---------------------------------------------------------------------------
class FakeDrawerView:
    def __init__(self, alpha_supported=True):
        self.alpha_supported = alpha_supported
        self.calls = []
        self.notes = []
        self.alpha = "unset"

    def drawer_hide_panel(self):
        self.calls.append("hide_panel")

    def drawer_show_panel(self):
        self.calls.append("show_panel")

    def drawer_show_tab(self):
        self.calls.append("show_tab")

    def drawer_hide_tab(self):
        self.calls.append("hide_tab")

    def drawer_set_tab_alpha(self, alpha):
        self.alpha = alpha
        self.calls.append(("alpha", alpha))

    def drawer_set_tab_hover(self, hovering):
        self.calls.append(("hover", bool(hovering)))

    def drawer_focus_input(self):
        self.calls.append("focus_input")

    def drawer_note(self, key, **fmt):
        self.notes.append((key, fmt))


class TestDrawerLogic(unittest.TestCase):
    def test_tab_geometry_keeps_thin_tab_at_right_edge(self):
        self.assertEqual(ai_bar.drawer_tab_geometry(1920, 1080, 20), "20x1080+1900+0")
        self.assertEqual(ai_bar.drawer_tab_geometry(1920, 1080, 8), "8x1080+1912+0")
        # 폭은 8~48px 사이로 제한된다(화면 오른쪽 끝)
        self.assertEqual(ai_bar.drawer_tab_geometry(1920, 1080, 200), "200x1080+1720+0")
        self.assertEqual(ai_bar.drawer_tab_geometry(800, 600, 4), "8x600+792+0")

    def test_panel_geometry_at_right_edge(self):
        self.assertEqual(ai_bar.drawer_panel_geometry(1920, 1080, 380), "380x1080+1540+0")

    def test_alpha_values(self):
        self.assertEqual(ai_bar.drawer_alpha_for(False, True), 0.25)
        self.assertEqual(ai_bar.drawer_alpha_for(True, True), 0.85)
        self.assertIsNone(ai_bar.drawer_alpha_for(True, False))

    def test_collapse_and_expand_sequence(self):
        view = FakeDrawerView()
        drawer = ai_bar.DrawerController(view, enabled=True)
        self.assertEqual(drawer.state, "expanded")
        self.assertTrue(drawer.collapse())
        self.assertEqual(drawer.state, "collapsed")
        self.assertIn("hide_panel", view.calls)
        self.assertIn("show_tab", view.calls)
        self.assertEqual(view.alpha, 0.25)
        self.assertEqual(view.notes[-1][0], "note.drawer_collapsed")
        self.assertFalse(drawer.collapse())
        self.assertTrue(drawer.expand())
        self.assertIn("focus_input", view.calls)
        self.assertIn("hide_tab", view.calls)
        self.assertEqual(view.notes[-1][0], "note.drawer_expanded")

    def test_hover_changes_alpha(self):
        view = FakeDrawerView()
        drawer = ai_bar.DrawerController(view)
        drawer.collapse()
        self.assertEqual(drawer.hover_tab(True), 0.85)
        self.assertTrue(drawer.hovering)
        self.assertEqual(drawer.hover_tab(False), 0.25)
        self.assertFalse(drawer.hovering)

    def test_hover_ignored_while_expanded(self):
        view = FakeDrawerView()
        drawer = ai_bar.DrawerController(view)
        self.assertIsNone(drawer.hover_tab(True))

    def test_without_alpha_support_uses_fallback_style(self):
        view = FakeDrawerView(alpha_supported=False)
        drawer = ai_bar.DrawerController(view)
        drawer.collapse()
        self.assertIsNone(view.alpha)

    def test_disabled_drawer_does_nothing(self):
        view = FakeDrawerView()
        drawer = ai_bar.DrawerController(view, enabled=False)
        self.assertFalse(drawer.collapse())
        self.assertEqual(view.notes[-1][0], "note.drawer_disabled")
        self.assertNotIn("hide_panel", view.calls)

    def test_disabling_drawer_expands_again(self):
        view = FakeDrawerView()
        drawer = ai_bar.DrawerController(view)
        drawer.collapse()
        drawer.set_enabled(False)
        self.assertEqual(drawer.state, "expanded")
        self.assertIn("hide_tab", view.calls)

    def test_click_tab_expands(self):
        view = FakeDrawerView()
        drawer = ai_bar.DrawerController(view)
        drawer.collapse()
        self.assertTrue(drawer.click_tab())
        self.assertEqual(drawer.state, "expanded")

    def test_toggle(self):
        drawer = ai_bar.DrawerController(FakeDrawerView())
        self.assertTrue(drawer.toggle())
        self.assertEqual(drawer.state, "collapsed")
        self.assertTrue(drawer.toggle())
        self.assertEqual(drawer.state, "expanded")


# ---------------------------------------------------------------------------
# 1.2.0 — GUI 스모크: 서랍 · 진행률 · 언어 전환
# ---------------------------------------------------------------------------
class NewGuiCase(unittest.TestCase):
    """1.2.0 기능용 공통 준비(가짜 tk + 임시 설정 + 목 서버)."""

    def setUp(self):
        self.server = MockOllama(ps=[]).start()
        self._orig_tk = (ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog)
        ai_bar.tk = fake_tk
        ai_bar.ttk = fake_tk.ttk
        ai_bar.tkfont = fake_tk.font
        ai_bar.filedialog = fake_tk
        self._cfg_env_before = os.environ.get("AI_BAR_CONFIG")
        handle, self._cfg_path = tempfile.mkstemp(suffix="-ai-bar.json")
        os.close(handle)
        os.unlink(self._cfg_path)
        os.environ["AI_BAR_CONFIG"] = self._cfg_path
        self.cfg = dict(ai_bar.DEFAULT_CONFIG)
        self.cfg["models"] = dict(ai_bar.DEFAULT_CONFIG["models"])
        self.cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"}})
        self.root = fake_tk.Tk()
        self.app = ai_bar.AIBarApp(self.root, self.cfg)

    def tearDown(self):
        self.server.stop()
        ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog = self._orig_tk
        ai_bar.set_language("ko")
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
        deadline = time.time() + timeout
        while time.time() < deadline:
            while True:
                try:
                    self.app._handle(self.app.events.get_nowait())
                except __import__("queue").Empty:
                    break
            if not self.app.busy and self.app.events.empty():
                return
            time.sleep(0.02)


class TestDrawerGui(NewGuiCase):
    def test_edge_handle_when_enabled(self):
        self.assertTrue(self.app.drawer.enabled)
        self.assertIsNotNone(self.app.edge)
        self.assertIsNotNone(self.app.edge_btn)
        self.assertTrue(self.app.edge.winfo_manager())
        self.assertFalse(self.app.edge_btn.winfo_manager())  # 호버 전에는 숨어 있다

    def test_edge_hover_shows_arrow(self):
        self.app.edge.event_generate("<Enter>", x=2, y=300)
        self.assertTrue(self.app.edge_btn.winfo_manager())
        self.assertEqual(self.app.edge_btn.cget("text"), "▶")
        self.app.edge.event_generate("<Leave>", x=2, y=300)
        self.assertFalse(self.app.edge_btn.winfo_manager())

    def test_moving_from_edge_onto_arrow_keeps_it_visible(self):
        """핸들 → ▶ 버튼으로 포인터가 옴겨도(NotifyInferior) 버튼이 사라지면 안 된다."""
        self.app.edge.event_generate("<Enter>", x=2, y=300)
        self.assertTrue(self.app.edge_btn.winfo_manager())
        self.app.edge.event_generate("<Leave>", detail="NotifyInferior", x=2, y=300)
        self.assertTrue(self.app.edge_btn.winfo_manager())
        self.app.edge_btn.event_generate("<Leave>", x=2, y=300)
        self.assertFalse(self.app.edge_btn.winfo_manager())

    def test_tab_leave_ignores_move_into_label(self):
        self.app._drawer_collapse()
        self.app.tab_label.event_generate("<Enter>", x=5, y=5)
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.85, places=2)
        self.app.tab_window.event_generate("<Leave>", detail="NotifyInferior", x=5, y=5)
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.85, places=2)
        self.app.tab_window.event_generate("<Leave>", x=5, y=5)
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.25, places=2)

    def test_collapse_hides_panel_and_leaves_thin_tab(self):
        self.assertTrue(self.app._drawer_collapse())
        self.assertEqual(self.app.drawer.state, "collapsed")
        self.assertFalse(self.root._viewable)  # 메인 창 숨김
        self.assertIsNotNone(self.app.tab_window)
        self.assertTrue(self.app.tab_window._viewable)
        self.assertEqual(self.app.tab_window._geometry, "20x1080+1900+0")
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.25, places=2)
        self.assertIn("서랍으로 접었습니다", self.app.chat.buffer)

    def test_tab_hover_brightens_and_leave_dims(self):
        self.app._drawer_collapse()
        self.app.tab_label.event_generate("<Enter>", x=5, y=5)
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.85, places=2)
        self.app.tab_label.event_generate("<Leave>", x=5, y=5)
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.25, places=2)

    def test_click_tab_restores_panel_and_input_focus(self):
        self.app._drawer_collapse()
        before = self.app.input.focus_calls
        self.app.tab_label.event_generate("<Button-1>", x=5, y=5)
        self.assertTrue(self.root._viewable)
        self.assertEqual(self.app.drawer.state, "expanded")
        self.assertFalse(self.app.tab_window._viewable)
        self.assertGreater(self.app.input.focus_calls, before)
        self.assertEqual(self.root._geometry, "380x1080+1540+0")
        self.assertIn("서랍에서 다시 열었습니다", self.app.chat.buffer)

    def test_drawer_off_has_no_edge_and_refuses(self):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                    "drawer": False})
        app = ai_bar.AIBarApp(fake_tk.Tk(), cfg)
        self.assertFalse(app.drawer.enabled)
        self.assertEqual(int(app.edge.cget("width") or 0), 0)  # 폭 0 = 보이지 않는 핸들
        self.assertFalse(app._drawer_collapse())
        self.assertIn("서랍(자동 숨김)이 꺼져 있습니다", app.chat.buffer)

    def test_enabling_drawer_in_settings_widens_handle(self):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                    "drawer": False})
        app = ai_bar.AIBarApp(fake_tk.Tk(), cfg)
        self.assertEqual(int(app.edge.cget("width") or 0), 0)
        dialog = ai_bar.SettingsDialog(app)
        dialog.drawer_var.set(True)
        dialog.save()
        self.assertTrue(app.drawer.enabled)
        self.assertEqual(int(app.edge.cget("width")), ai_bar.DRAWER_HANDLE_WIDTH)
        self.assertTrue(app._drawer_collapse())

    def test_alpha_supported_probe(self):
        self.assertTrue(self.app.alpha_supported)  # fake_tk 는 -alpha 를 기억한다

    # --- 1.2.1: fake_tk 전용 속성 제거 · 핸들/상단 접기 버튼 · 탭 창 옵션 ------
    def test_edge_handle_is_wide_enough(self):
        """1.2.1: 왼쪽 핸들을 14~16px 로 넓혀 창틀 경계와 구분해 잡기 쉽게."""
        self.assertTrue(14 <= ai_bar.DRAWER_HANDLE_WIDTH <= 16)
        self.assertEqual(int(self.app.edge.cget("width")), ai_bar.DRAWER_HANDLE_WIDTH)
        self.assertEqual(int(self.app.cfg["drawer_handle_width"]), ai_bar.DRAWER_HANDLE_WIDTH)

    def test_old_default_handle_width_is_migrated(self):
        """1.2.0 이 저장한 기본값 12px 은 사용자가 고른 값이 아니므로 16px 로 넓힌다."""
        cfg = ai_bar.normalize_config({"drawer_handle_width": 12})
        self.assertEqual(cfg["drawer_handle_width"], ai_bar.DRAWER_HANDLE_WIDTH)
        # 사용자가 직접 고른 20/8 같은 값은 그대로 둔다
        self.assertEqual(ai_bar.normalize_config({"drawer_handle_width": 20})["drawer_handle_width"], 20)
        self.assertEqual(ai_bar.normalize_config({"drawer_handle_width": 8})["drawer_handle_width"], 8)

    def test_edge_hover_uses_flag_and_winfo_manager_not_fake_packed(self):
        """▶ 표시 여부는 플래그 + winfo_manager() 로만 판단한다(.packed 는 실제 tkinter 에 없다)."""
        self.assertFalse(hasattr(fake_tk.Widget, "packed"))
        self.assertFalse(hasattr(fake_tk.Button(master=None), "packed"))
        self.assertFalse(self.app._edge_btn_shown)
        self.assertEqual(self.app.edge_btn.winfo_manager(), "")
        self.app.edge.event_generate("<Enter>", x=2, y=300)
        self.assertTrue(self.app._edge_btn_shown)
        self.assertEqual(self.app.edge_btn.winfo_manager(), "pack")
        self.assertEqual(self.app.edge.cget("bg"), ai_bar.PANEL)  # 핸들 영역이 밝아진다
        self.app.edge.event_generate("<Leave>", x=2, y=300)
        self.assertFalse(self.app._edge_btn_shown)
        self.assertEqual(self.app.edge_btn.winfo_manager(), "")
        self.assertEqual(self.app.edge.cget("bg"), ai_bar.BG)

    def test_repeated_edge_enter_does_not_double_pack(self):
        """Enter 가 여러 번 와도 한 번만 pack 한다(중복 pack 은 실제 Tk 에서 순서를 흔든다)."""
        calls = []
        original = self.app.edge_btn.pack

        def counting(**kw):
            calls.append(kw)
            return original(**kw)

        self.app.edge_btn.pack = counting
        self.app.edge.event_generate("<Enter>", x=2, y=300)
        self.app.edge.event_generate("<Enter>", x=2, y=300)
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.app._edge_btn_shown)

    def test_clicking_handle_area_collapses(self):
        """▶ 가 아직 그려지기 전에도 핸들 아무 곳이나 누르면 접힌다."""
        self.app.edge.event_generate("<Button-1>", x=4, y=300)
        self.assertTrue(self.app.drawer.collapsed)

    def test_topbar_has_collapse_button_next_to_close(self):
        self.assertIsNotNone(self.app.collapse_btn)
        self.assertEqual(self.app.collapse_btn.cget("text"), "▶")
        self.assertEqual(self.app.collapse_btn.cget("state"), "normal")
        # ✕ 바로 왼쪽에 붙어 있다(✕ 다음에 side=right 로 배치)
        siblings = list(self.app.topbar.children)
        self.assertEqual(siblings.index(self.app.collapse_btn), siblings.index(self.app.close_btn) + 1)
        self.app.collapse_btn.invoke()
        self.assertTrue(self.app.drawer.collapsed)
        self.assertFalse(self.root._viewable)

    def test_topbar_collapse_button_disabled_when_drawer_off(self):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                    "drawer": False})
        app = ai_bar.AIBarApp(fake_tk.Tk(), cfg)
        self.assertEqual(app.collapse_btn.cget("state"), "disabled")
        self.assertFalse(app._drawer_collapse())  # 비활성이라도 직접 부르면 안내만
        dialog = ai_bar.SettingsDialog(app)
        dialog.drawer_var.set(True)
        dialog.save()
        self.assertEqual(app.collapse_btn.cget("state"), "normal")

    def test_collapse_button_has_tooltip(self):
        texts = [tip.text for tip in self.app._tooltips]
        self.assertIn("서랍으로 접기", texts)

    def test_tab_window_alpha_options_set_without_error(self):
        """overrideredirect · -topmost · -alpha 가 실제 Toplevel 에서도 예외 없이 걸린다."""
        self.assertTrue(self.app._drawer_collapse())
        win = self.app.tab_window
        self.assertTrue(win._over)                       # overrideredirect(True)
        self.assertIs(win._attrs.get("-topmost"), True)  # attributes("-topmost", True)
        self.assertAlmostEqual(win._alpha, 0.25, places=2)  # -alpha 적용
        self.assertEqual(win.winfo_manager(), "")

    def test_tab_alpha_unsupported_falls_back_to_opaque(self):
        """-alpha 를 무시하는 컴포지터면 예외 없이 불투명한 또렷한 탭으로 대체."""
        self.app._drawer_collapse()

        def _reject(*args):
            raise fake_tk.TclError("alpha not supported")

        self.app.tab_window.attributes = _reject
        self.app.drawer_set_tab_alpha(0.25)  # 예외가 새어 나오면 실패
        self.assertEqual(self.app.tab_label.cget("fg"), ai_bar.FG)
        self.assertEqual(self.app.tab_label.cget("bg"), ai_bar.PANEL_DARK)
        # 폴백(불투명) 에서는 호버를 벗어나도 화살표를 흐리지 않는다(어두운 배경에 묻힘 방지)
        self.app.drawer_set_tab_hover(True)
        self.assertEqual(self.app.tab_label.cget("fg"), ai_bar.ACCENT)
        self.app.drawer_set_tab_hover(False)
        self.assertEqual(self.app.tab_label.cget("fg"), ai_bar.FG)

    def test_set_tab_alpha_reports_support(self):
        self.app._drawer_collapse()
        self.assertTrue(self.app._set_tab_alpha(0.5))
        self.assertAlmostEqual(self.app.tab_window._alpha, 0.5, places=2)
        self.app.tab_window.attributes = lambda *a: (_ for _ in ()).throw(fake_tk.TclError("x"))
        self.assertFalse(self.app._set_tab_alpha(0.5))


class TestProgressGui(NewGuiCase):
    def test_progress_event_updates_status_and_gauge(self):
        self.app._handle({"type": "progress", "percent": 65, "stage": "load",
                          "elapsed": 4.0, "text": "모델 불러오는 중… 65% (4s)"})
        self.assertEqual(self.app.status_label.cget("text"), "모델 불러오는 중… 65% (4s)")
        self.assertTrue(self.app.progress_frame.winfo_manager())
        self.assertAlmostEqual(float(self.app.progress_fill.place_info.get("relwidth")), 0.65, places=3)

    def test_done_event_fills_gauge_then_hides(self):
        self.app._handle({"type": "progress", "percent": 60, "stage": "load", "text": "60%"})
        self.app._handle({"type": "progress", "percent": 100, "stage": "done", "text": "100%"})
        self.assertAlmostEqual(float(self.app.progress_fill.place_info.get("relwidth")), 1.0, places=3)
        self.assertTrue(any(call[1] == self.app._hide_progress for call in self.root._after))
        self.app._hide_progress()
        self.assertFalse(self.app.progress_frame.winfo_manager())

    def test_delta_hides_gauge(self):
        self.app._handle({"type": "progress", "percent": 40, "stage": "load", "text": "40%"})
        self.assertTrue(self.app.progress_frame.winfo_manager())
        self.app._handle({"type": "delta", "text": "네"})
        self.assertFalse(self.app.progress_frame.winfo_manager())
        self.assertIn("네", self.app.chat.buffer)

    def test_send_flow_shows_progress_for_slow_model(self):
        self.server.delay_first = 0.4
        self.server.responses = ["늦은 응답입니다"]
        self.app.input.insert("1.0", "안녕")
        self.app._on_send()
        self._drain()
        self.assertIn("늦은 응답입니다", self.app.chat.buffer)
        self.assertFalse(self.app.progress_frame.winfo_manager())
        self.assertEqual(self.app.status_label.cget("text"), "대기")


class TestI18nGui(NewGuiCase):
    def test_app_labels_in_english(self):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                    "language": "en"})
        app = ai_bar.AIBarApp(fake_tk.Tk(), cfg)
        self.assertEqual(app.send_btn.cget("text"), "Send ⏎")
        self.assertEqual(app.stop_btn.cget("text"), "■ Stop")
        self.assertEqual(app.top_check.cget("text"), "Always on top")
        self.assertEqual(app.status_label.cget("text"), "Ready")
        self.assertIn("Chat in the right sidebar", app.chat.buffer)
        self.assertEqual(app.version_label.cget("text"), "v1.2.3")

    def test_all_four_languages_build(self):
        for code in ai_bar.LANGUAGES:
            cfg = dict(ai_bar.DEFAULT_CONFIG)
            cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                        "language": code})
            app = ai_bar.AIBarApp(fake_tk.Tk(), cfg)
            self.assertEqual(ai_bar.get_language(), code)
            self.assertEqual(app.send_btn.cget("text"), ai_bar.tr("button.send"))
            self.assertEqual(app.status_label.cget("text"), ai_bar.tr("status.idle"))

    def test_settings_dialog_offers_four_languages(self):
        dialog = ai_bar.SettingsDialog(self.app)
        self.assertEqual(dialog.language_combo.get_values(),
                         ["한국어 (ko)", "English (en)", "日本語 (ja)", "中文 (zh)"])
        self.assertEqual(dialog.language_var.get(), "한국어 (ko)")

    def test_settings_language_change_applies_without_restart(self):
        dialog = ai_bar.SettingsDialog(self.app)
        self.assertEqual(self.app.send_btn.cget("text"), "전송 ⏎")
        dialog.language_var.set("日本語 (ja)")
        dialog.save()
        self.assertEqual(self.app.cfg["language"], "ja")
        self.assertEqual(ai_bar.get_language(), "ja")
        self.assertEqual(self.app.send_btn.cget("text"), "送信 ⏎")
        self.assertEqual(self.app.top_check.cget("text"), "常に手前")
        self.assertEqual(self.app.status_label.cget("text"), "待機")
        self.assertIn("言語: 日本語 (ja)", self.app.chat.buffer)
        self.assertEqual(ai_bar.load_config(self._cfg_path)["language"], "ja")
        again = ai_bar.SettingsDialog(self.app)
        self.assertEqual(again.language_var.get(), "日本語 (ja)")

    def test_settings_language_to_chinese_and_back(self):
        dialog = ai_bar.SettingsDialog(self.app)
        dialog.language_var.set("中文 (zh)")
        dialog.save()
        self.assertEqual(self.app.send_btn.cget("text"), "发送 ⏎")
        dialog = ai_bar.SettingsDialog(self.app)
        dialog.language_var.set("한국어 (ko)")
        dialog.save()
        self.assertEqual(self.app.send_btn.cget("text"), "전송 ⏎")
        self.assertEqual(ai_bar.load_config(self._cfg_path)["language"], "ko")

    def test_settings_saves_drawer_checkbox(self):
        dialog = ai_bar.SettingsDialog(self.app)
        self.assertTrue(dialog.drawer_var.get())
        dialog.drawer_var.set(False)
        dialog.save()
        self.assertFalse(self.app.cfg["drawer"])
        self.assertFalse(self.app.drawer.enabled)
        self.assertFalse(ai_bar.load_config(self._cfg_path)["drawer"])

    def test_menu_labels_follow_language(self):
        self.app._show_model_menu(["llama3.2:3b"], 10, 20)
        menu = [w for w in self.root.children if isinstance(w, fake_tk.Menu)][-1]
        self.assertIn("⚙ 설정 열기…", menu.labels())
        ai_bar.set_language("en")
        self.app._retranslate()
        self.app._show_model_menu(["llama3.2:3b"], 10, 20)
        menu = [w for w in self.root.children if isinstance(w, fake_tk.Menu)][-1]
        self.assertIn("⚙ Open settings…", menu.labels())


class TestTooltips(NewGuiCase):
    def test_icon_buttons_have_tooltips(self):
        texts = [tip.text for tip in self.app._tooltips]
        self.assertIn("닫기", texts)
        self.assertIn("설정 열기", texts)
        self.assertIn("서랍으로 접기", texts)
        self.assertIn("현재 화면을 찍어 첨부", texts)

    def test_tooltip_shows_and_hides(self):
        tip = self.app._tooltips[0]
        window = tip._show()
        self.assertIsNotNone(window)
        labels = [child for child in window.children if isinstance(child, fake_tk.Label)]
        self.assertEqual(labels[0].cget("text"), "닫기")
        tip._hide()
        self.assertIsNone(tip.window)
        ai_bar.set_language("en")
        self.assertEqual(tip.text, "Close")

    def test_tooltip_stays_inside_screen(self):
        tip = self.app._tooltips[0]
        tip._pointer = (5000, 5000)  # 화면 밖 좌표
        x, y = tip._position()
        self.assertLessEqual(x, 1920 - 200)
        self.assertLessEqual(y, 1080 - 30)
        tip._pointer = (100, 200)
        x, y = tip._position()
        self.assertGreaterEqual(x, 100)
        self.assertGreaterEqual(y, 200)

    def test_tab_tooltip_follows_language(self):
        self.app._drawer_collapse()
        self.assertEqual(self.app.tab_tip.text, "서랍에서 열기")
        ai_bar.set_language("zh")
        self.assertEqual(self.app.tab_tip.text, "从抽屉展开")

    def test_hovering_edge_schedules_tooltip_without_error(self):
        self.app.edge.event_generate("<Enter>", x=2, y=300)
        self.app.edge.event_generate("<Leave>", x=2, y=300)
        self.assertTrue(self.app.edge_btn is not None)


# ---------------------------------------------------------------------------
# 1.2.1 — 실제 tkinter 호환성 검사 (가짜 tk 에만 있는 속성을 앱이 쓰면 잡아낸다)
# ---------------------------------------------------------------------------
class TestRealTkinterCompat(unittest.TestCase):
    """`tests/fake_tk.py` 에만 있는 이름을 앱 코드가 쓰면 실제 우분투에서만 터진다.

    1.2.0 의 `AttributeError: 'Button' object has no attribute 'packed'` 가 바로 그것이다.
    실제 tkinter 소스를 정적으로 읽어(화면·libtk 없이) 앱이 위젯에 쓰는 이름을 대조한다.
    """

    @classmethod
    def setUpClass(cls):
        cls.api = tk_api_check.real_tkinter_api()
        cls.source = (ROOT / "ai_bar.py").read_text(encoding="utf-8")

    def setUp(self):
        if not self.api:
            self.skipTest("tkinter 소스를 찾을 수 없음")

    def test_real_tkinter_api_is_read(self):
        """tkinter 소스에서 위젯 API 를 실제로 뽑아냈는지(검사기가 돌고 있는지)."""
        misc = set()
        for classes in self.api.values():
            for attrs in classes.values():
                misc |= attrs
        for name in ("pack", "pack_forget", "winfo_manager", "winfo_ismapped",
                     "overrideredirect", "attributes", "configure", "cget", "bind"):
            self.assertIn(name, misc)
        self.assertNotIn("packed", misc)  # 실제 tkinter 에는 .packed 가 없다

    def test_app_uses_only_real_tkinter_widget_attributes(self):
        problems = tk_api_check.fake_only_attributes(self.source, self.api)
        message = "; ".join(f"{cls}.{attr} (line {lineno})" for cls, attr, lineno in problems)
        self.assertEqual(problems, [], f"실제 tkinter 에 없는 속성/메서드: {message}")

    def test_checker_catches_the_1_2_0_bug(self):
        """검사기 자체가 1.2.0 의 `self.edge_btn.packed` 를 잡아내는지 확인."""
        assert "self._edge_btn_visible()" in self.source
        broken = self.source.replace("if not self._edge_btn_visible():",
                                     "if not self.edge_btn.packed:")
        self.assertNotEqual(broken, self.source)
        problems = tk_api_check.fake_only_attributes(broken, self.api)
        self.assertIn("packed", [attr for _, attr, _ in problems])

    def test_fake_tk_offers_no_packed_attribute(self):
        """fake_tk 도 실제 tkinter 처럼 `.packed` 없이 winfo_manager() 로 배치를 알린다."""
        self.assertFalse(hasattr(fake_tk.Widget, "packed"))
        self.assertFalse(hasattr(fake_tk.Button, "packed"))
        self.assertFalse(hasattr(fake_tk.Toplevel, "packed"))

    def test_command_block_uses_only_real_tkinter(self):
        """새 명령어 블록(Text)도 실제 tkinter 에 있는 이름만 쓸다(1.2.0 교훈)."""
        node = None
        for item in ast.walk(ast.parse(self.source)):
            if isinstance(item, ast.ClassDef) and item.name == "CommandBlock":
                node = item
        self.assertIsNotNone(node, "CommandBlock 클래스를 찾지 못함")
        defined = set()
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defined.add(item.name)
            elif isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        defined.add(target.id)
        for item in ast.walk(node):   # self.x = ... (인스턴스 속성)도 클래스가 정의한 이름
            if (isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name)
                    and item.value.id == "self" and isinstance(item.ctx, ast.Store)):
                defined.add(item.attr)
        used = set()
        for item in ast.walk(node):
            if (isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name)
                    and item.value.id == "self"):
                used.add(item.attr)
        known = set()
        for classes in self.api.values():
            for attrs in classes.values():
                known |= attrs
        unknown = sorted((used - defined) - known)
        self.assertEqual(unknown, [], f"실제 tkinter 에 없는 이름: {unknown}")

    def test_fake_tk_winfo_manager_matches_tkinter_semantics(self):
        widget = fake_tk.Frame()
        self.assertEqual(widget.winfo_manager(), "")
        widget.pack(side="left")
        self.assertEqual(widget.winfo_manager(), "pack")
        widget.pack_forget()
        self.assertEqual(widget.winfo_manager(), "")
        widget.grid(row=0, column=0)
        self.assertEqual(widget.winfo_manager(), "grid")
        widget.grid_forget()
        widget.place(x=1, y=2)
        self.assertEqual(widget.winfo_manager(), "place")
        widget.place_forget()
        self.assertEqual(widget.winfo_manager(), "")


class TestLiveTkSmoke(unittest.TestCase):
    """진짜 tkinter 창으로 한 번 돌려 본다(화면·python3-tk 가 있는 환경에서만).

    헤드리스(CI·컨테이너)에서는 tkinter import 또는 Tk() 생성이 실패하므로 skip 한다.
    우분투처럼 실제 화면이 있으면 1.2.0 의 ▶ 버그를 포함한 서랍 동작을 그대로 검증한다.
    """

    def setUp(self):
        try:
            import tkinter  # noqa: F401
            root = tkinter.Tk()
        except Exception as exc:  # ImportError(libtk 없음) 또는 TclError(DISPLAY 없음)
            self.skipTest(f"실제 tkinter/디스플레이 없음: {exc}")
        root.withdraw()
        self.root = root
        self._orig = (ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog)
        import tkinter as tk
        import tkinter.filedialog as filedialog
        import tkinter.font as tkfont
        import tkinter.ttk as ttk
        ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog = tk, ttk, tkfont, filedialog
        self.server = MockOllama(ps=[]).start()
        self._cfg_env_before = os.environ.get("AI_BAR_CONFIG")
        handle, self._cfg_path = tempfile.mkstemp(suffix="-ai-bar.json")
        os.close(handle)
        os.unlink(self._cfg_path)
        os.environ["AI_BAR_CONFIG"] = self._cfg_path
        self.app = None

    def tearDown(self):
        try:
            if self.app is not None:
                self.app.root.destroy()
            self.root.destroy()
        except Exception:
            pass
        self.server.stop()
        ai_bar.tk, ai_bar.ttk, ai_bar.tkfont, ai_bar.filedialog = self._orig
        ai_bar.set_language("ko")
        if self._cfg_env_before is None:
            os.environ.pop("AI_BAR_CONFIG", None)
        else:
            os.environ["AI_BAR_CONFIG"] = self._cfg_env_before
        for suffix in ("", ".tmp"):
            try:
                os.unlink(self._cfg_path + suffix)
            except OSError:
                pass

    def _build(self, **overrides):
        cfg = dict(ai_bar.DEFAULT_CONFIG)
        cfg.update({"ollama_url": self.server.url, "models": {"ollama": "qwen2.5-coder:1.5b"},
                    "width": 380, "always_on_top": False})
        cfg.update(overrides)
        self.app = ai_bar.AIBarApp(self.root, cfg)
        self.root.update_idletasks()
        return self.app

    def test_edge_arrow_appears_on_hover_in_real_tk(self):
        """1.2.0 의 AttributeError 재현 지점: 실제 tkinter.Button 에는 .packed 가 없다."""
        app = self._build()
        self.assertFalse(hasattr(app.edge_btn, "packed"))
        self.assertEqual(app.edge_btn.winfo_manager(), "")
        app.edge.event_generate("<Enter>", x=3, y=200)
        self.root.update()
        self.assertEqual(app.edge_btn.winfo_manager(), "pack")
        self.assertTrue(app.edge_btn.winfo_ismapped())
        app.edge.event_generate("<Leave>", x=3, y=200)
        self.root.update()
        self.assertEqual(app.edge_btn.winfo_manager(), "")

    def test_collapse_and_expand_in_real_tk(self):
        app = self._build()
        app.collapse_btn.invoke()
        self.root.update()
        self.assertTrue(app.drawer.collapsed)
        self.assertFalse(self.root.winfo_viewable())
        win = app.tab_window
        self.assertIsNotNone(win)
        self.root.update()
        self.assertTrue(win.winfo_viewable())
        self.assertEqual(win.winfo_manager(), "")        # overrideredirect → 배치관리자 없음
        self.assertTrue(int(win.overrideredirect()))
        # 탭을 누르면 다시 펼쳐지고 입력창에 포커스가 돌아온다
        win.event_generate("<Button-1>", x=2, y=2)
        self.root.update()
        self.assertFalse(app.drawer.collapsed)
        self.assertTrue(self.root.winfo_viewable())

    def test_drawer_off_has_zero_width_edge_in_real_tk(self):
        app = self._build(drawer=False)
        self.assertEqual(int(app.edge.cget("width")), 0)
        self.assertEqual(app.collapse_btn.cget("state"), "disabled")


# ---------------------------------------------------------------------------
# 1.2.2 — 노란 명령어 블록 드래그 복사 · 툴팁 잔상 · sudo 암호 창 · 패키징
# ---------------------------------------------------------------------------
class TestCommandBlockCopy(NewGuiCase):
    """명령어(`$ ...`) 블록이 본문과 똑같이 선택·복사되는지(사진의 노란 글자 문제)."""

    def test_exec_start_renders_selectable_text_block(self):
        self.app._handle({"type": "exec_start",
                          "command": "xdotool key super+w type 'chrome' key Return key alt+F4"})
        block = self.app._command_blocks[-1]
        self.assertTrue(getattr(block, "is_command_block", False))
        self.assertIsInstance(block, fake_tk.Text)      # Label 이 아니라 Text 위젯
        self.assertEqual(block.cget("state"), "disabled")  # 읽기 전용(보기만) — 선택은 된다
        self.assertEqual(block.cget("wrap"), "char")
        self.assertIn("$ xdotool key super+w", block.text_content())
        self.assertIn(block, self.app.chat.windows)     # 채팅창 안에 들어가 있다

    def test_block_click_takes_its_own_focus(self):
        self.app._handle({"type": "exec_start", "command": "df -h"})
        block = self.app._command_blocks[-1]
        before_input = self.app.input.focus_calls
        block.event_generate("<Button-1>", x=3, y=3)
        self.assertGreater(block.focus_forced, 0)        # 클릭하면 블록에 포커스
        self.assertEqual(self.app.input.focus_calls, before_input)  # 입력창이 가로채지 않는다

    def test_root_click_on_block_does_not_send_focus_to_input(self):
        self.app._handle({"type": "exec_start", "command": "ls -al"})
        block = self.app._command_blocks[-1]
        before = self.app.input.focus_calls
        self.root.event_generate("<Button-1>", x=1, y=1, widget=block)
        self.assertEqual(self.app.input.focus_calls, before)

    def test_click_on_chat_body_focuses_chat_not_input(self):
        before = self.app.input.focus_calls
        self.root.event_generate("<Button-1>", x=1, y=1, widget=self.app.chat)
        self.assertEqual(self.app.input.focus_calls, before)
        self.assertGreater(self.app.chat.focus_forced, 0)

    def test_copy_all_puts_command_on_clipboard(self):
        self.app._handle({"type": "exec_start", "command": "ls -al"})
        block = self.app._command_blocks[-1]
        copied = []
        block.clipboard_append = lambda text, **kw: copied.append(text)
        self.assertEqual(block.copy_all(), "$ ls -al")
        self.assertEqual(copied, ["$ ls -al"])

    def test_copy_selection_uses_selected_text(self):
        self.app._handle({"type": "exec_start", "command": "ls -al"})
        block = self.app._command_blocks[-1]
        copied = []
        block.clipboard_append = lambda text, **kw: copied.append(text)
        block.get = lambda first="1.0", last=None: "ls -al" if first == "sel.first" else ""
        self.assertEqual(block.copy_selection(), "ls -al")
        self.assertEqual(copied, ["ls -al"])

    def test_ctrl_c_and_right_click_are_bound(self):
        self.app._handle({"type": "exec_start", "command": "df -h"})
        block = self.app._command_blocks[-1]
        for sequence in ("<Control-c>", "<Button-1>", "<Button-3>", "<Configure>"):
            self.assertIn(sequence, block._binds)

    def test_pending_run_row_keeps_full_copyable_command(self):
        long_command = "find . -name '*.log' -size +10M -exec ls -lh {} \\;  # " + "x" * 120
        self.app._handle({"type": "pending", "commands": [long_command]})
        self.assertEqual(len(self.app.chat.windows), 1)   # ▶ 실행 버튼이 있는 한 줄
        row = self.app.chat.windows[0]
        blocks = [c for c in row.children if getattr(c, "is_command_block", False)]
        self.assertEqual(len(blocks), 1)
        self.assertIn("x" * 120, blocks[0].text_content())  # 잘라 보여 주지 않는다(복사 가능)

    def test_new_chat_drops_command_blocks(self):
        self.app._handle({"type": "exec_start", "command": "df -h"})
        self.app._on_new_chat()
        self.assertEqual(self.app._command_blocks, [])
        self.assertEqual(self.app.command_texts(), [])

    def test_estimate_lines_matches_wrapping(self):
        block_cls = ai_bar.command_block_class()
        self.assertEqual(block_cls.estimate_lines("$ ls", 40), 1)
        self.assertEqual(block_cls.estimate_lines("x" * 80, 40), 2)
        self.assertEqual(block_cls.estimate_lines("a\nb", 40), 2)
        self.assertEqual(block_cls.estimate_lines("x" * 4000, 40), block_cls.MAX_LINES)

    def test_block_text_is_copied_by_right_click_menu(self):
        self.app._handle({"type": "exec_start", "command": "uptime"})
        block = self.app._command_blocks[-1]
        block._popup(type("E", (), {"x_root": 5, "y_root": 5})())
        menus = [w for w in block.children if isinstance(w, fake_tk.Menu)]
        self.assertTrue(menus)
        self.assertEqual(menus[-1].labels(), [ai_bar.tr("menu.copy_selection"), ai_bar.tr("menu.copy_all")])


# ---------------------------------------------------------------------------
# 1.2.3 — 답변마다 단색 복사 아이콘 · 본문 드래그 선택 복사
# ---------------------------------------------------------------------------
class TestAnswerCopy(NewGuiCase):
    """답변 말풍선 아래 복사 아이콘과, 본문 드래그 선택 → Ctrl+C 복사."""

    def _answer(self, *parts, end="done"):
        for part in parts:
            self.app._handle({"type": "delta", "text": part})
        self.app._handle({"type": end})

    def _copy_button(self, index=-1):
        return self.app._copy_rows[index][1]

    # --- 복사 아이콘 ------------------------------------------------------
    def test_answer_gets_one_copy_icon(self):
        self._answer("확인했습니다. ", "디스크는 64% 남았습니다.")
        self.assertEqual(self.app.answer_copy_texts(), ["확인했습니다. 디스크는 64% 남았습니다."])
        button = self._copy_button()
        self.assertTrue(getattr(button, "is_copy_button", False))
        self.assertIsInstance(button, fake_tk.Canvas)
        row = button.master
        self.assertIn(row, self.app.chat.windows)      # 채팅창 안에 들어가 있다

    def test_icon_is_drawn_monochrome_not_emoji(self):
        """📋 이모지 대신 단색 선 모양(겹친 종이 두 장)을 그린다."""
        self._answer("안녕하세요")
        button = self._copy_button()
        shapes = [item for item in button.items if item.get("type") == "rectangle"]
        self.assertEqual(len(shapes), 2)                       # 앞·뒤 종이 두 장
        self.assertTrue(all(item.get("outline") == ai_bar.MUTED for item in shapes))
        self.assertFalse([item for item in button.items if item.get("type") == "text"])
        self.assertNotIn("📋", str(button.items))
        self.assertEqual(button.cget("cursor"), "hand2")

    def test_one_click_copies_the_whole_answer(self):
        self._answer("줄 1\n", "줄 2")
        button = self._copy_button()
        copied = []
        button.clipboard_append = lambda text, **kw: copied.append(text)
        button.event_generate("<Button-1>", x=8, y=8)
        self.assertEqual(copied, ["줄 1\n줄 2"])
        self.assertTrue(button._copied)

    def test_icon_flashes_a_check_then_returns(self):
        self._answer("복사할 답변")
        button = self._copy_button()
        button.clipboard_append = lambda text, **kw: None
        button.copy()
        self.assertEqual(len([i for i in button.items if i.get("type") == "line"]), 1)
        button._reset_icon()
        self.assertFalse(button._copied)
        self.assertEqual(len([i for i in button.items if i.get("type") == "rectangle"]), 2)

    def test_hover_brightens_the_icon(self):
        self._answer("hover")
        button = self._copy_button()
        button.event_generate("<Enter>", x=2, y=2)
        outlines = {item.get("outline") for item in button.items}
        self.assertEqual(outlines, {ai_bar.FG})
        button.event_generate("<Leave>", x=2, y=2)
        self.assertEqual({item.get("outline") for item in button.items}, {ai_bar.MUTED})

    def test_status_bar_says_copied(self):
        self._answer("답변")
        self._copy_button()._on_copy("답변")
        self.assertEqual(self.app.status_label.cget("text"), ai_bar.tr("note.copied"))

    def test_copy_tooltip_follows_language(self):
        self._answer("답변")
        tips = [tip for tip in ai_bar._Tooltip._active
                if getattr(tip.widget, "is_copy_button", False)]
        self.assertTrue(tips)
        self.assertEqual(tips[-1].text, "이 답변 전체 복사")
        ai_bar.set_language("en")
        self.assertEqual(tips[-1].text, "Copy this whole answer")

    # --- 답변 경계 ---------------------------------------------------------
    def test_copy_skips_command_notes_shown_between(self):
        """명령 실행 안내·결과가 답변 사이에 꺼어도 복사되는 것은 모델 글자뿐이다."""
        self.app._handle({"type": "delta", "text": "확인합니다.\n"})
        self.app._handle({"type": "pending", "commands": ["ls -al"]})
        self.app._handle({"type": "exec_start", "command": "ls -al"})
        self.app._handle({"type": "delta", "text": "결과는 위와 같습니다."})
        self.app._handle({"type": "done"})
        text = self.app.answer_copy_texts()[-1]
        self.assertEqual(text, "확인합니다.\n결과는 위와 같습니다.")
        self.assertNotIn("$ ls -al", text)
        self.assertNotIn(ai_bar.tr("note.pending", count=1), text)

    def test_each_answer_has_its_own_icon(self):
        self._answer("첫 번째 답변")
        self.app._handle({"type": "user", "text": "다시"})
        self.app._handle({"type": "delta", "text": "두 번째 답변"})
        self.app._handle({"type": "done"})
        self.assertEqual(self.app.answer_copy_texts(), ["첫 번째 답변", "두 번째 답변"])

    def test_user_message_and_welcome_have_no_icon(self):
        self.app._handle({"type": "user", "text": "질문"})
        self.assertEqual(self.app._copy_rows, [])

    def test_error_and_cancel_keep_what_was_written(self):
        self.app._handle({"type": "delta", "text": "일부만 온 답변"})
        self.app._handle({"type": "error", "text": "boom"})
        self.assertEqual(self.app.answer_copy_texts(), ["일부만 온 답변"])
        self.app._handle({"type": "delta", "text": "중지된 답변"})
        self.app._handle({"type": "cancelled"})
        self.assertEqual(self.app.answer_copy_texts()[-1], "중지된 답변")

    def test_empty_answer_adds_no_icon(self):
        self.app._handle({"type": "done"})
        self.assertEqual(self.app._copy_rows, [])

    def test_new_chat_drops_copy_rows(self):
        self._answer("답변")
        self.app._on_new_chat()
        self.assertEqual(self.app._copy_rows, [])
        self.assertEqual(self.app.answer_copy_texts(), [])

    def test_copy_button_does_not_steal_input_focus(self):
        self._answer("답변")
        button = self._copy_button()
        before = self.app.input.focus_calls
        self.root.event_generate("<Button-1>", x=1, y=1, widget=button)
        self.assertEqual(self.app.input.focus_calls, before)

    # --- 본문 선택 복사 ---------------------------------------------------
    def test_chat_body_looks_selectable(self):
        self.assertEqual(self.app.chat.cget("cursor"), "xterm")

    def test_ctrl_c_copies_the_selection(self):
        self.app.chat.get = lambda first=None, last=None: (
            "고른 부분" if first == "sel.first" else "")
        copied = []
        self.root.clipboard_append = lambda text, **kw: copied.append(text)
        for sequence in ("<Control-c>", "<Control-C>"):
            self.assertIn(sequence, self.app.chat._binds)
        self.app.chat.event_generate("<Control-c>", x=1, y=1)
        self.assertEqual(copied, ["고른 부분"])
        self.assertEqual(self.app.status_label.cget("text"), ai_bar.tr("note.copied"))

    def test_ctrl_c_without_selection_copies_nothing(self):
        copied = []
        self.root.clipboard_append = lambda text, **kw: copied.append(text)
        self.assertIsNone(self.app._copy_chat_selection())
        self.assertEqual(copied, [])

    def test_right_click_menu_offers_selection_copy(self):
        labels = [entry["label"] for entry in self.app.menu.entries if entry.get("label")]
        self.assertIn(ai_bar.tr("menu.copy_selection"), labels)
        self.assertIn(ai_bar.tr("menu.copy_all"), labels)

    def test_copy_row_follows_chat_width(self):
        self._answer("답변")
        self.app.chat.winfo_width = lambda: 400
        self.app._sync_copy_rows()
        self.assertEqual(int(self._copy_button().master.cget("width")), 382)


class TestTooltipDismiss(NewGuiCase):
    """툴팁이 창/바탕화면에 남지 않는지 — 사진의 "서랍으로 접기"·"서랍에서 열기" 잔상."""

    def test_new_tooltip_hides_the_previous_one(self):
        first, second = self.app._tooltips[0], self.app._tooltips[1]
        first._show()
        second._show()
        self.assertIsNone(first.window)
        self.assertEqual(ai_bar._Tooltip.show_count(), 1)
        second.hide()

    def test_hide_all_clears_every_window(self):
        self.app._tooltips[0]._show()
        self.app._tooltips[1]._show()
        ai_bar._Tooltip.hide_all()
        self.assertEqual(ai_bar._Tooltip.show_count(), 0)

    def test_collapse_drawer_clears_tooltips(self):
        tip = self.app._tooltips[0]
        tip._show()
        self.assertIsNotNone(tip.window)
        self.app._drawer_collapse()
        self.assertEqual(ai_bar._Tooltip.show_count(), 0)

    def test_leave_cancels_pending_schedule(self):
        tip = self.app._tooltips[0]
        tip._schedule()
        self.assertIsNotNone(tip._after_id)
        tip.hide()
        self.assertIsNone(tip._after_id)   # 늦게 뜨지 않는다
        self.assertIsNone(tip.window)

    def test_button_press_and_unmap_hide_tooltip(self):
        tip = self.app._tooltips[0]
        tip._show()
        tip.widget.event_generate("<ButtonPress>", x=1, y=1)
        self.assertIsNone(tip.window)
        tip._show()
        tip.widget.event_generate("<Unmap>")
        self.assertIsNone(tip.window)

    def test_window_events_hide_all_tooltips(self):
        tip = self.app._tooltips[0]
        tip._show()
        self.root.event_generate("<FocusOut>")
        self.assertEqual(ai_bar._Tooltip.show_count(), 0)
        tip._show()
        self.root.event_generate("<ButtonPress>", x=1, y=1)
        self.assertEqual(ai_bar._Tooltip.show_count(), 0)

    def test_tooltip_is_not_shown_above_a_hidden_window(self):
        tip = self.app._tooltips[0]
        self.root.withdraw()
        self.assertIsNone(tip._show())
        self.root.deiconify()

    def test_tab_tooltips_are_tracked(self):
        self.app._drawer_collapse()
        self.assertTrue(self.app.tab_tips)
        self.app.tab_tips[0]._show()
        self.assertEqual(ai_bar._Tooltip.show_count(), 1)

    def test_new_chat_tip_is_translated(self):
        for code in ai_bar.LANGUAGES:
            ai_bar.set_language(code)
            text = ai_bar.tr("tip.new_chat")
            self.assertNotEqual(text, "tip.new_chat", f"{code}: 번역 키가 그대로 보임")
            self.assertTrue(text.strip())

    def test_retranslate_hides_open_tooltips(self):
        self.app._tooltips[0]._show()
        self.app._retranslate()
        self.assertEqual(ai_bar._Tooltip.show_count(), 0)


class TestTranslationsComplete(unittest.TestCase):
    """tr(...)·툴팁 키가 4개 국어(ko/en/ja/zh)에 모두 있는지 전수 검사."""

    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "ai_bar.py").read_text(encoding="utf-8")

    def _keys_used_in_source(self):
        keys = set()
        for node in ast.walk(ast.parse(self.source)):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in ("tr", "_Tooltip"):
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                keys.add(first.value)
        return keys

    def test_every_key_has_four_languages(self):
        keys = self._keys_used_in_source()
        self.assertGreater(len(keys), 50)
        problems = []
        for key in sorted(keys):
            entry = ai_bar.TEXT.get(key)
            if not isinstance(entry, dict):
                problems.append(f"{key}: 사전에 없음")
                continue
            for code in ai_bar.LANGUAGES:
                if not str(entry.get(code) or "").strip():
                    problems.append(f"{key}: {code} 번역 없음")
        self.assertEqual(problems, [], "; ".join(problems))

    def test_tooltip_keys_are_registered(self):
        """_Tooltip 에 넘기는 키가 모두 TEXT 에 있다(사진의 tip.new_chat 처럼 키가 노출되지 않게)."""
        keys = set()
        for node in ast.walk(ast.parse(self.source)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "_Tooltip" and len(node.args) >= 2):
                second = node.args[1]
                if isinstance(second, ast.Constant) and isinstance(second.value, str):
                    keys.add(second.value)
        self.assertIn("tip.new_chat", keys)
        self.assertIn("tip.expand_drawer", keys)
        for key in sorted(keys):
            self.assertIn(key, ai_bar.TEXT)


class TestSudoSupport(unittest.TestCase):
    """sudo 암호 — xdotool 설치 같은 관리자 명령이 터미널 없이도 되게."""

    def test_sudo_detection(self):
        self.assertTrue(ai_bar.uses_sudo("sudo apt install xdotool"))
        self.assertTrue(ai_bar.uses_sudo("cd /tmp && sudo make install"))
        self.assertTrue(ai_bar.uses_sudo("ls; sudo -k"))
        self.assertTrue(ai_bar.uses_sudo("  sudo   reboot"))
        self.assertFalse(ai_bar.uses_sudo("echo sudo is a word"))
        self.assertFalse(ai_bar.uses_sudo("echo 'sudo apt install x'"))
        self.assertFalse(ai_bar.uses_sudo("ls -al"))
        self.assertFalse(ai_bar.uses_sudo(""))

    def test_password_error_detection(self):
        korean = ("sudo: 암호를 읽으려면 터미널이 필요합니다; -S 옵션을 사용하여 표준 입력으로부터 "
                  "읽어오거나 askpass 도우미를 설정하십시오\nsudo: 암호가 필요합니다")
        self.assertTrue(ai_bar.looks_like_sudo_password_error(korean))
        self.assertTrue(ai_bar.looks_like_sudo_password_error(
            "sudo: a terminal is required to read the password"))
        self.assertTrue(ai_bar.looks_like_sudo_password_error(
            "sudo: no askpass program specified, try setting SUDO_ASKPASS"))
        self.assertFalse(ai_bar.looks_like_sudo_password_error("/bin/sh: 1: xdotool: not found"))
        self.assertFalse(ai_bar.looks_like_sudo_password_error(""))

    def test_askpass_helper_is_private_and_removed(self):
        path = ai_bar.write_askpass_helper("p'w 1")
        try:
            self.assertTrue(os.path.exists(path))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
            text = Path(path).read_text(encoding="utf-8")
            self.assertIn("#!/bin/sh", text)
            self.assertNotIn("p'w 1", text)   # shlex.quote 로 감싼다(그대로 노출하지 않음)
            proc = subprocess.run([path], capture_output=True, text=True)
            self.assertEqual(proc.stdout.strip(), "p'w 1")
        finally:
            ai_bar.remove_askpass_helper(path)
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.dirname(path)))


class TestShellRunnerSudo(unittest.TestCase):
    """가짜 sudo 로 askpass 경로를 실제로 돌려 본다(암호를 그대로 넘기는지)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ai-bar-fake-sudo-")
        fake = Path(self.tmp) / "sudo"
        fake.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"-n\" ]; then exit 1; fi\n"          # sudo -n true → 암호 필요
            "pw=$(\"$SUDO_ASKPASS\")\n"
            "if [ \"$pw\" = \"pw123\" ]; then echo \"ran with password\"; exit 0; fi\n"
            "echo 'sudo: 1 incorrect password attempt' >&2; exit 1\n",
            encoding="utf-8")
        fake.chmod(0o755)
        self._path = os.environ.get("PATH", "")
        os.environ["PATH"] = self.tmp + os.pathsep + self._path

    def tearDown(self):
        os.environ["PATH"] = self._path
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_asks_for_password_and_runs(self):
        prompts = []

        def ask(command):
            prompts.append(command)
            return "pw123"

        result = ai_bar.ShellRunner(askpass=ask).run("sudo apt-get install xdotool")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertIn("ran with password", result.stdout)
        self.assertEqual(prompts, ["sudo apt-get install xdotool"])
        leftovers = list(Path(tempfile.gettempdir()).glob(ai_bar.ASKPASS_DIR_PREFIX + "*"))
        self.assertEqual(leftovers, [], "임시 askpass 도우미가 남아 있음")

    def test_wrong_password_is_reported(self):
        result = ai_bar.ShellRunner(askpass=lambda cmd: "nope").run("sudo echo hi")
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("incorrect password", result.stderr)

    def test_cancel_keeps_old_behaviour(self):
        result = ai_bar.ShellRunner(askpass=lambda cmd: None).run("sudo echo hi")
        self.assertNotEqual(result.exit_code, 0)

    def test_askpass_not_called_without_sudo(self):
        calls = []

        def ask(command):
            calls.append(command)
            return "pw123"

        result = ai_bar.ShellRunner(askpass=ask).run("echo no-sudo")
        self.assertEqual(calls, [])
        self.assertEqual(result.stdout.strip(), "no-sudo")

    def test_runner_without_askpass_still_runs_commands(self):
        result = ai_bar.ShellRunner().run("echo plain")
        self.assertEqual(result.stdout.strip(), "plain")


class TestSudoDialog(NewGuiCase):
    """sudo 암호 창이 작업 스레드와 메인 스레드 사이에서 값을 주고받는지."""

    def _next_sudo_event(self, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            while not self.app.events.empty():
                event = self.app.events.get_nowait()
                if event.get("type") == "sudo_ask":
                    return event
            time.sleep(0.01)
        self.fail("sudo_ask 이벤트가 오지 않음")

    def _ask_in_thread(self, command):
        result = {}

        def worker():
            result["value"] = self.app._ask_sudo_password(command)

        thread = threading.Thread(target=worker)
        thread.start()
        return thread, result

    def _button(self, text):
        buttons = []

        def walk(widget):
            for child in getattr(widget, "children", []):
                if isinstance(child, fake_tk.Button):
                    buttons.append(child)
                walk(child)

        walk(self.app._sudo_dialog)
        matches = [b for b in buttons if b.cget("text") == text]
        self.assertTrue(matches, f"{text} 버튼이 없다")
        return matches[0]

    def test_dialog_returns_typed_password(self):
        thread, result = self._ask_in_thread("sudo apt-get install xdotool")
        self.app._handle(self._next_sudo_event())
        self.assertIsNotNone(self.app._sudo_dialog)
        self.app._sudo_entry_var.set("pw123")
        self._button(ai_bar.tr("sudo.ok")).invoke()
        thread.join(3)
        self.assertEqual(result.get("value"), "pw123")
        self.assertIsNone(self.app._sudo_dialog)
        self.assertIn("sudo 암호", self.app.chat.buffer)

    def test_dialog_cancel_returns_none(self):
        thread, result = self._ask_in_thread("sudo reboot")
        self.app._handle(self._next_sudo_event())
        self._button(ai_bar.tr("sudo.cancel")).invoke()
        thread.join(3)
        self.assertIsNone(result.get("value"))
        self.assertIsNone(self.app._sudo_password)

    def test_password_is_reused_for_a_few_minutes(self):
        self.app._sudo_password = "cached"
        self.app._sudo_password_time = time.monotonic()
        self.assertEqual(self.app._ask_sudo_password("sudo ls"), "cached")
        self.app._sudo_password_time = 0.0
        self.assertFalse(self.app._ask_sudo_password("sudo ls"))  # 만료 → 창을 띄우려 함(메인 스레드라 None)

    def test_closing_app_drops_saved_password(self):
        self.app._sudo_password = "secret"
        self.app._on_close()
        self.assertIsNone(self.app._sudo_password)


class TestPackaging(unittest.TestCase):
    """deb 메타데이터·버전 표기(1.2.3)."""

    def test_control_depends_on_gui_tools(self):
        text = (ROOT / "packaging" / "control.in").read_text(encoding="utf-8")
        depends = [line for line in text.splitlines() if line.startswith("Depends:")][0]
        for name in ("python3", "python3-tk", "xdotool", "scrot"):
            self.assertIn(name, depends)
        self.assertIn("@VERSION@", text)

    def test_build_script_defaults_to_current_version(self):
        text = (ROOT / "packaging" / "build_deb.sh").read_text(encoding="utf-8")
        self.assertIn('VERSION="${VERSION:-' + ai_bar.APP_VERSION + '}"', text)

    def test_readme_names_the_current_deb(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"ai-bar_{ai_bar.APP_VERSION}_all.deb", readme)



if __name__ == "__main__":
    unittest.main(verbosity=2)
