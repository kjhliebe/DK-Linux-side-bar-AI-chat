#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_bar.py — 리눅스 미니PC용 초경량 AI 사이드바 (tkinter + Ollama)

이 파일 하나로 동작합니다. (표준 라이브러리 + python3-tk 만 사용, pip 불필요)

  실행:  python3 ai_bar.py
         ai-bar              (deb 패키지로 설치한 경우)

핵심
  * 화면 오른쪽 세로 바 (기본 폭 380px, 화면 높이)
  * Ollama /api/chat 스트리밍 + 아주 짧은(≈120토큰) 시스템 프롬프트 → 소형 모델도 빠름
  * AI가 ```bash 블록(또는 [CMD]...[/CMD])으로 낸 명령을 파싱해 실행,
    결과(종료코드/stdout/stderr)를 보여주고 모델에 1회 후속 요약을 요청
    (자동 실행 OFF면 ▶ 실행 버튼, 연속 자동 실행은 최대 3회)
  * ⚙ 설정에서 /api/tags 로 로컬 모델 목록 자동 로드
  * 📎 사진/파일 첨부 (이미지는 images 배열로, 문서는 내용 일부를 프롬프트에)
  * 🖥️ 화면 제어(GUI) — 켜면 짧은 안내 3줄만 프롬프트에 추가, AI가 [SCREENSHOT] 으로
    화면 캡처를 요청하면 scrot 등 설치된 도구로 찍어 다음 턴에 images 로 첨부한다.
    (꺼져 있으면 기존 ≈130토큰 프롬프트 그대로 → 소형 모델 속도 유지)
  * 맨 아래 아주 작은 상태 바에서 모델 확인 + ▾ 로 즉시 모델 변경
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "ai-bar"
APP_VERSION = "1.1.1"
DEFAULT_OLLAMA_URL = "http://localhost:11434"

# tkinter 는 GUI 실행 시점에만 로드한다(헤드리스 로직 테스트를 위해).
# main() 에서 이 전역 변수들을 실제 모듈로 채운다.
tk = None
ttk = None
tkfont = None
filedialog = None


# ---------------------------------------------------------------------------
# 색상 / 기본값
# ---------------------------------------------------------------------------
BG = "#1b1d21"
PANEL = "#23262b"
PANEL_DARK = "#15171a"
INPUT_BG = "#2a2d33"
FG = "#e6e6e6"
MUTED = "#8b929c"
ACCENT = "#3d7eff"
USER_FG = "#8ecbff"
USER_BG = "#202833"
CMD_FG = "#ffd479"
CMD_BG = "#2a2d33"
OUT_FG = "#a5e6a5"
OUT_BG = "#191b1f"
ERR_FG = "#ff8a8a"
OK_FG = "#6fcf97"

PROVIDERS = ("ollama", "openai", "anthropic")
PROVIDER_LABELS = {
    "ollama": "Ollama (로컬)",
    "openai": "OpenAI 호환 (GPT·Groq·OpenRouter·Gemini)",
    "anthropic": "Anthropic Claude",
}
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
DEFAULT_ANTHROPIC_BASE = "https://api.anthropic.com"

# 설정 파일 판. 1.1.1 에서 borderless 기본값(True → False)을 바꾸며 올렸다.
CONFIG_REV = 2

DEFAULT_CONFIG = {
    "provider": "ollama",                                            # ollama | openai | anthropic
    "models": {"ollama": "", "openai": "gpt-4o-mini", "anthropic": "claude-3-5-haiku-latest"},
    "ollama_url": DEFAULT_OLLAMA_URL,
    "openai_base_url": DEFAULT_OPENAI_BASE,
    "openai_key": "",
    "anthropic_base_url": DEFAULT_ANTHROPIC_BASE,
    "anthropic_key": "",
    "auto_exec": False,        # 확인 없이 바로 셸 실행
    "gui_control": False,      # 🖥️ 화면 제어(GUI) — 스크린샷 + xdotool/wmctrl 안내
    "max_screenshots": 2,      # 한 번의 요청에서 자동 화면 캡처 최대 횟수
    "always_on_top": True,     # 항상 위
    # 제목표시줄 없는 바 형태. 기본은 False(일반 창) — overrideredirect(True) 창은
    # 일부 X11/Wayland 환경에서 키보드 포커스를 못 받아 입력창에 글자(특히 한글 IME)가
    # 안 들어간다. True 로 직접 켜도 클릭 시 포커스를 강제로 주도록 보강해 두었다.
    "borderless": False,
    "width": 380,
    "max_auto_runs": 3,        # 한 번의 요청에서 최대 연속 자동 실행 횟수
    "history_limit": 8,        # 모델에 보내는 최근 메시지 수 (작을수록 빠름)
    "num_ctx": 2048,
    "num_predict": 400,
    "timeout": 300,            # 응답 대기(초)
    "command_timeout": 120,    # 셸 명령 제한 시간(초)
    "max_attach_chars": 2000,  # 첨부 텍스트 파일에서 프롬프트로 넣을 최대 글자 수
    "config_rev": CONFIG_REV,  # 설정 파일 판(마이그레이션 1회 표시)
}

MAX_OUTPUT_CHARS = 4000        # 화면에 보여줄 명령 출력 최대 길이
MAX_MODEL_OUTPUT_CHARS = 2500  # 모델에 되돌려줄 명령 출력 최대 길이
MAX_ATTACHMENTS = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024

# 아주 짧은 시스템 프롬프트 (≈120 토큰). 여기에 기능을 더 넣지 말 것.
SYSTEM_PROMPT = (
    "너는 리눅스 터미널 조수다. 규칙:\n"
    "1) 답은 1~2문장으로 아주 짧게.\n"
    "2) 시스템·파일을 다룰 때는 설명 대신 ```bash 코드블록에 명령만 쓴다.\n"
    "3) 삭제·설치·sudo·재부팅은 실행 전에 한 줄로 먼저 묻는다.\n"
    "4) 명령 실행 결과를 받으면 다음 명령 또는 1문장 요약만 한다.\n"
    "5) 모르면 추측하지 말고 확인용 명령을 쓴다."
)

# 🖥️ 화면 제어가 켜졌을 때만 덧붙이는 안내(3줄). 꺼져 있으면 SYSTEM_PROMPT 그대로.
GUI_PROMPT_EXTRA = (
    "6) 화면 제어 ON, 해상도 {size}. 지금 화면을 봐야 하면 답에 [SCREENSHOT] 만 쓴다(턴당 {max_shots}회).\n"
    "7) 클릭·입력·창은 ```bash 에 xdotool/wmctrl: xdotool mousemove X Y click 1 · xdotool type '글' · xdotool key Return · wmctrl -a '창제목'.\n"
    "8) 조작 전 [SCREENSHOT] 으로 좌표를 확인하고, 결제·삭제·전송은 먼저 묻는다."
)

# 화면 캡처 도구(설치된 것 자동 탐지, 앞에서부터 시도). {path} 는 출력 PNG 경로.
CAPTURE_TOOLS = (
    ("scrot", ("scrot", "-o", "{path}")),
    ("gnome-screenshot", ("gnome-screenshot", "-f", "{path}")),
    ("import", ("import", "-window", "root", "{path}")),
    ("grim", ("grim", "{path}")),
    ("spectacle", ("spectacle", "-b", "-n", "-o", "{path}")),
    ("maim", ("maim", "{path}")),
    ("xfce4-screenshooter", ("xfce4-screenshooter", "-f", "-s", "{path}")),
)
GUI_TOOLS = ("xdotool", "wmctrl")
CAPTURE_INSTALL_HINT = "화면 캡처 도구가 없습니다. `sudo apt install scrot` (또는 gnome-screenshot / imagemagick) 후 다시 시도하세요."
GUI_TOOLS_INSTALL_HINT = "마우스·키보드 제어 도구가 없습니다. `sudo apt install xdotool wmctrl`"

# 화면을 실제로 볼 수 있는(비전) 모델인지 알아보는 힌트. True/False/None(모르겠음).
VISION_MODEL_HINTS = (
    "llava", "bakllava", "gemma3", "qwen2.5vl", "qwen2.5-vl", "qwen2-vl", "minicpm-v",
    "moondream", "llama3.2-vision", "llama3.2:11b", "pixtral", "internvl",
    "gpt-4o", "gpt-4.1", "gpt-5", "claude-3", "claude-sonnet", "claude-opus", "gemini",
)
TEXT_MODEL_HINTS = (
    "qwen2.5-coder", "qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b", "qwen3:0.6b",
    "llama3.2:1b", "llama3.2:3b", "deepseek", "phi", "tinyllama", "mistral", "codellama",
)
SCREENSHOT_TAG = "[SCREENSHOT]"
_SCREENSHOT_RE = re.compile(r"\[\s*SCREENSHOT\s*\]", re.IGNORECASE)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
SHELL_LANGS = {"", "bash", "sh", "shell", "zsh", "console", "cmd", "term", "terminal", "commands"}


# ---------------------------------------------------------------------------
# 설정 파일
# ---------------------------------------------------------------------------
def config_path() -> Path:
    override = os.environ.get("AI_BAR_CONFIG")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "linux-ai-bar" / "config.json"


def load_config(path=None) -> dict:
    p = Path(path) if path else config_path()
    cfg = dict(DEFAULT_CONFIG)
    cfg["models"] = dict(DEFAULT_CONFIG["models"])  # 공유 dict 오염 방지
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return normalize_config(cfg)
    except Exception:
        return normalize_config(cfg)
    if isinstance(data, dict):
        for key in DEFAULT_CONFIG:
            if key in data and data[key] is not None:
                if key == "models":
                    merged = dict(DEFAULT_CONFIG["models"])
                    if isinstance(data[key], dict):
                        merged.update({k: v for k, v in data[key].items() if isinstance(v, str)})
                    cfg["models"] = merged
                else:
                    cfg[key] = data[key]
        for key, value in data.items():  # 알 수 없는 키도 보존(사용자 메모용)
            if key not in cfg:
                cfg[key] = value
        if data.get("model") and not cfg["models"].get("ollama"):
            cfg["models"]["ollama"] = str(data["model"])  # 구버전 설정 마이그레이션
        migrate_config(cfg, data)
    return normalize_config(cfg)


def migrate_config(cfg: dict, raw: dict):
    """옛 config.json 을 지금 기본값에 맞춘다(한 번만).

    1.1.0 이하에는 `borderless` 를 화면에서 고르는 항목이 없었고, 저장할 때 기본값
    True(제목표시줄 없는 바)가 그대로 파일에 남았다. 그 True 는 사용자가 고른 값이
    아니라 옛 기본값이므로, 한 번만 일반 창(False)으로 옮겨 우분투 X11/Wayland 에서
    키보드·한글 IME 입력이 되게 한다. config_rev 가 있는(=1.1.1 이후 저장된) 파일은
    손대지 않으므로, 나중에 직접 `"borderless": true` 로 바꾼 설정은 그대로 유지된다.
    """
    if not isinstance(raw, dict):
        return False
    try:
        rev = int(raw.get("config_rev") or 1)
    except (TypeError, ValueError):
        rev = 1
    if rev >= CONFIG_REV:
        return False
    changed = False
    if as_bool(raw.get("borderless"), False):
        cfg["borderless"] = False
        changed = True
    cfg["config_rev"] = CONFIG_REV
    return changed


def normalize_config(cfg: dict) -> dict:
    models = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
    legacy = str(cfg.get("model") or "").strip()
    if legacy and not models.get("ollama"):
        models = dict(models)
        models["ollama"] = legacy
    provider = str(cfg.get("provider") or "ollama").lower()
    cfg["provider"] = provider if provider in PROVIDERS else "ollama"
    cfg["ollama_url"] = str(cfg.get("ollama_url") or DEFAULT_OLLAMA_URL).strip().rstrip("/")
    cfg["openai_base_url"] = str(cfg.get("openai_base_url") or DEFAULT_OPENAI_BASE).strip().rstrip("/")
    cfg["anthropic_base_url"] = str(cfg.get("anthropic_base_url") or DEFAULT_ANTHROPIC_BASE).strip().rstrip("/")
    cfg["openai_key"] = str(cfg.get("openai_key") or "").strip()
    cfg["anthropic_key"] = str(cfg.get("anthropic_key") or "").strip()
    cfg["models"] = {p: str(models.get(p) or DEFAULT_CONFIG["models"].get(p, "")) for p in PROVIDERS}
    cfg["gui_control"] = as_bool(cfg.get("gui_control"))
    cfg["borderless"] = as_bool(cfg.get("borderless"), bool(DEFAULT_CONFIG["borderless"]))
    cfg["always_on_top"] = as_bool(cfg.get("always_on_top"), bool(DEFAULT_CONFIG["always_on_top"]))
    try:
        cfg["max_screenshots"] = max(0, int(cfg.get("max_screenshots", 2)))
    except (TypeError, ValueError):
        cfg["max_screenshots"] = 2
    return cfg


def as_bool(value, default: bool = False) -> bool:
    """설정 파일의 true/"true"/1 등을 안전하게 불린으로 바꾼다."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on", "y"):
            return True
        if text in ("0", "false", "no", "off", "n", ""):
            return False
    return default


def active_model(cfg: dict) -> str:
    return (cfg.get("models") or {}).get(cfg.get("provider") or "ollama") or ""


def set_active_model(cfg: dict, name: str):
    provider = cfg.get("provider") or "ollama"
    cfg.setdefault("models", {})[provider] = (name or "").strip()


def save_config(cfg: dict, path=None) -> bool:
    """설정 저장. API 키가 들어가므로 파일 0600, 폴더 0700 으로 보호한다."""
    p = Path(path) if path else config_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(p.parent, 0o700)
        except OSError:
            pass
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(p)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 순수 로직 (GUI·네트워크 없음 → 단위 테스트 대상)
# ---------------------------------------------------------------------------
def estimate_tokens(text: str) -> int:
    """아주 거친 토큰 추정: 영문 4자≈1토큰, 한글 등 비ASCII 1자≈1토큰."""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    other = len(text) - ascii_chars
    return int(ascii_chars / 4) + other


def truncate_output(text: str, max_chars: int = MAX_OUTPUT_CHARS, head: int = None, tail: int = 900) -> str:
    """긴 출력을 앞뒤만 남기고 자른다."""
    text = text if isinstance(text, str) else str(text)
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    if head is None:
        head = max(0, max_chars - tail)
    head = min(head, max_chars)
    tail = min(tail, max_chars - head)
    omitted = len(text) - head - tail
    if omitted <= 0:
        return text[:max_chars]
    return f"{text[:head]}\n… (중간 {omitted}자 생략) …\n{text[-tail:] if tail else ''}"


def clean_command(raw: str) -> str:
    """모델이 붙인 프롬프트 기호($, #)와 앞뒤 공백을 정리한다."""
    if not raw:
        return ""
    lines = []
    for line in raw.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith("$ "):
            line = stripped[2:]
        elif stripped == "$":
            continue
        elif stripped.startswith("# ") and not lines:
            # 첫 줄이 주석이면 통째로 주석일 수 있으므로 유지하되, 흔한 프롬프트 표기는 제거
            line = stripped
        lines.append(line.rstrip())
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    result = "\n".join(lines)
    if not result.strip() or all(l.strip().startswith("#") for l in result.split("\n")):
        return ""
    return result


_FENCE_RE = re.compile(r"```[ \t]*([A-Za-z0-9_+.-]*)[ \t]*\r?\n(.*?)(?:```|\Z)", re.DOTALL)
_CMD_TAG_RE = re.compile(r"\[CMD\](.*?)\[/CMD\]", re.DOTALL | re.IGNORECASE)


def extract_commands(text: str) -> list[str]:
    """AI 응답에서 실행할 셸 명령을 순서대로 뽑는다.

    지원: ```bash / ```sh / ```shell / ```console / 언어 없는 ``` 블록, [CMD]...[/CMD]
    python 등 다른 언어 블록은 실행하지 않는다.
    """
    if not text:
        return []
    found: list[tuple[int, str]] = []
    for m in _FENCE_RE.finditer(text):
        lang = (m.group(1) or "").strip().lower()
        if lang not in SHELL_LANGS:
            continue
        cmd = clean_command(m.group(2))
        if cmd:
            found.append((m.start(), cmd))
    for m in _CMD_TAG_RE.finditer(text):
        cmd = clean_command(m.group(1))
        if cmd:
            found.append((m.start(), cmd))
    found.sort(key=lambda item: item[0])

    commands: list[str] = []
    for _, cmd in found:
        if not commands or commands[-1] != cmd:
            commands.append(cmd)
    return commands


def parse_tags_payload(payload) -> list[str]:
    """/api/tags 응답 → 모델 이름 목록(중복 제거·정렬)."""
    names: list[str] = []
    if not isinstance(payload, dict):
        return names
    models = payload.get("models")
    if not isinstance(models, list):
        return names
    for item in models:
        if isinstance(item, dict):
            name = item.get("name") or item.get("model")
            if isinstance(name, str) and name.strip():
                names.append(name.strip())
        elif isinstance(item, str) and item.strip():
            names.append(item.strip())
    seen = set()
    unique = []
    for name in names:
        if name not in seen:
            seen.add(name)
            unique.append(name)
    return sorted(unique, key=str.lower)


def human_size(num_bytes: float) -> str:
    n = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def sniff_image_mime(b64_data: str) -> str:
    """base64 이미지 앞부분을 보고 media type 을 추정한다(OpenAI/Anthropic 용)."""
    try:
        head = base64.b64decode((b64_data or "")[:24])
    except Exception:
        return "image/png"
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if head.startswith(b"GIF8"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def api_url(base: str, path: str) -> str:
    """베이스 URL 에 /v1 경로를 한 번만 붙인다. (…/v1 로 끝나면 그대로)"""
    base = (base or "").strip().rstrip("/")
    if not base:
        return path
    if base.endswith("/v1"):
        return base + path
    return base + "/v1" + path


def load_attachment(path: str, max_text_chars: int = 2000) -> dict:
    """첨부 파일을 읽어 {'kind':'image'|'text', ...} 로 만든다."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(str(p))
    size = p.stat().st_size
    ext = p.suffix.lower()
    info = {"path": str(p), "name": p.name, "ext": ext, "size": size}
    if ext in IMAGE_EXTS:
        if size > MAX_IMAGE_BYTES:
            raise ValueError(f"이미지가 너무 큽니다({human_size(size)}). {human_size(MAX_IMAGE_BYTES)} 이하만 첨부하세요.")
        info["kind"] = "image"
        info["b64"] = base64.b64encode(p.read_bytes()).decode("ascii")
        return info
    raw = p.read_bytes()
    if b"\x00" in raw[:4096]:
        info.update({"kind": "text", "text": "", "binary": True, "truncated": False})
        return info
    text = raw.decode("utf-8", errors="replace")
    truncated = len(text) > max_text_chars
    info.update({
        "kind": "text",
        "text": text[:max_text_chars] if truncated else text,
        "binary": False,
        "truncated": truncated,
    })
    return info


def attachment_prompt_block(att: dict, max_text_chars: int = 2000) -> str:
    """텍스트 첨부를 프롬프트에 넣을 형태로 만든다."""
    head = f"[첨부 파일: {att.get('name')}] 경로: {att.get('path')} ({human_size(att.get('size', 0))})"
    if att.get("binary"):
        return head + "\n(이진 파일이라 내용은 넣지 않았습니다. 필요한 정보만 경로로 확인하세요.)"
    body = att.get("text") or ""
    if att.get("truncated"):
        body += f"\n… (앞 {max_text_chars}자만 표시)"
    return f"{head}\n--- 내용 시작 ---\n{body}\n--- 내용 끝 ---"


def build_user_message(text: str, attachments=None, max_text_chars: int = 2000):
    """입력 텍스트 + 첨부 → (모델에 보낼 content, images 배열, 화면에 보여줄 display)."""
    text = (text or "").strip()
    attachments = attachments or []
    images: list[str] = []
    blocks: list[str] = []
    names: list[str] = []
    for att in attachments:
        names.append(att.get("name", "첨부"))
        if att.get("kind") == "image":
            if att.get("b64"):
                images.append(att["b64"])
        else:
            blocks.append(attachment_prompt_block(att, max_text_chars))
    content = text
    if blocks:
        content = (content + "\n\n" if content else "") + "\n\n".join(blocks)
    if images and not content:
        content = "첨부한 이미지를 봐 주세요."
    display = text
    if names:
        prefix = "🖼 " if images else "📎 "
        display = (display + "\n" if display else "") + prefix + ", ".join(names)
    return content, images, display


def build_options(num_ctx: int = 2048, num_predict: int = 400) -> dict:
    opts = {"temperature": 0.2, "num_ctx": int(num_ctx), "num_predict": int(num_predict)}
    return opts


# --- 시스템 프롬프트 분기 (GUI 제어 ON/OFF) -------------------------------
def screen_size_text(size=None) -> str:
    try:
        return f"{int(size[0])}x{int(size[1])}"
    except Exception:
        return "알 수 없음"


def build_system_prompt(gui_control: bool = False, screen_size=None, max_screenshots: int = 2) -> str:
    """GUI 제어 OFF → 기존 130토큰 프롬프트 그대로(속도 유지). ON → 짧은 안내 3줄만 추가."""
    if not gui_control:
        return SYSTEM_PROMPT
    try:
        shots = max(1, int(max_screenshots))
    except Exception:
        shots = 2
    return SYSTEM_PROMPT + "\n" + GUI_PROMPT_EXTRA.format(
        size=screen_size_text(screen_size), max_shots=shots
    )


def wants_screenshot(text: str) -> bool:
    """모델 응답에 [SCREENSHOT] 요청이 들어 있는지."""
    return bool(text and _SCREENSHOT_RE.search(text))


def count_screenshot_requests(text: str) -> int:
    if not text:
        return 0
    return len(_SCREENSHOT_RE.findall(text))


def strip_screenshot_tags(text: str) -> str:
    """표시용: [SCREENSHOT] 태그를 빈 문자열로 바꾸고 앞뒤 공백을 정리한다."""
    return _SCREENSHOT_RE.sub("", text or "").strip()


def looks_like_vision_model(name: str):
    """비전 모델 여부 추정 — True(볼 수 있음) / False(못 봄) / None(모름). 안내 문구용."""
    text = (name or "").strip().lower()
    if not text:
        return None
    if any(hint in text for hint in VISION_MODEL_HINTS):
        return True
    if any(hint in text for hint in TEXT_MODEL_HINTS):
        return False
    return None


def gui_tool_status(which=None) -> dict:
    """설치된 캡처 도구와 xdotool/wmctrl 유무. 테스트에서는 which 를 바꿔 넣는다."""
    finder = which or shutil.which

    def has(name: str) -> bool:
        try:
            return bool(finder(name))
        except Exception:
            return False

    return {
        "capture": [name for name, _ in CAPTURE_TOOLS if has(name)],
        "xdotool": has("xdotool"),
        "wmctrl": has("wmctrl"),
    }


# ---------------------------------------------------------------------------
# 백엔드(공급자) 클라이언트 — 표준 라이브러리 urllib 만 사용
# ---------------------------------------------------------------------------
class BackendError(Exception):
    pass


OllamaError = BackendError  # 예전 이름 호환


class OllamaClient:
    def __init__(self, base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 300):
        self.base_url = (base_url or DEFAULT_OLLAMA_URL).strip().rstrip("/")
        self.timeout = float(timeout)

    def _url(self, path: str) -> str:
        return self.base_url + path

    @staticmethod
    def chat_payload(model: str, messages: list, options: dict = None, stream: bool = True) -> dict:
        return {
            "model": model,
            "messages": messages,
            "stream": bool(stream),
            "options": dict(options or {}),
            "keep_alive": "30m",
        }

    def list_models(self) -> list[str]:
        req = urllib.request.Request(self._url("/api/tags"), method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 15)) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            raise BackendError(f"HTTP {exc.code}: {body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise BackendError(
                f"Ollama에 연결할 수 없습니다 ({self.base_url}). 터미널에서 `ollama serve` 가 떠 있는지 확인하세요."
            ) from exc
        except (TimeoutError, OSError) as exc:
            raise BackendError(f"Ollama 응답 시간 초과 ({self.base_url}): {exc}") from exc
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except Exception as exc:
            raise BackendError(f"/api/tags 응답을 해석할 수 없습니다: {exc}") from exc
        return parse_tags_payload(payload)

    def chat_stream(self, model: str, messages: list, options: dict = None, cancel=None):
        if not model:
            raise BackendError("모델이 선택되지 않았습니다. ⚙ 설정에서 모델을 고르세요.")
        payload = self.chat_payload(model, messages, options, stream=True)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._url("/api/chat"),
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    if cancel is not None and cancel.is_set():
                        return
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line.decode("utf-8", "replace"))
                    except Exception:
                        continue
                    if obj.get("error"):
                        raise BackendError(_explain_error(str(obj["error"])))
                    piece = (obj.get("message") or {}).get("content") or ""
                    if piece:
                        yield piece
                    if obj.get("done"):
                        return
        except BackendError:
            raise
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:400]
            raise BackendError(_explain_error(f"HTTP {exc.code}: {body or exc.reason}")) from exc
        except urllib.error.URLError as exc:
            raise BackendError(
                f"Ollama에 연결할 수 없습니다 ({self.base_url}). `ollama serve` 실행 여부와 주소를 확인하세요."
            ) from exc
        except (TimeoutError, OSError) as exc:
            raise BackendError(f"응답 대기 시간이 초과되었습니다({self.timeout:.0f}초): {exc}") from exc


def _explain_error(message: str) -> str:
    text = message or ""
    low = text.lower()
    if "not found" in low and "model" in low:
        return f"{text} — `ollama list` 로 정확한 모델 이름을 확인하거나 `ollama pull <모델>` 하세요."
    if "does not support images" in low or ("image" in low and "support" in low):
        return f"{text} — 이 모델은 사진을 못 봅니다. llava, gemma3, qwen2.5vl 같은 비전 모델로 바꾸세요."
    return text


# --- HTTP/SSE 공통 (OpenAI 호환·Anthropic) -------------------------------
def _iter_sse(resp):
    """SSE 응답에서 data: 본문만 순서대로 꺼낸다."""
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            yield line[5:].strip()


def _http_error_text(status: int, body: str) -> str:
    message = ""
    try:
        obj = json.loads(body)
    except Exception:
        obj = None
    if isinstance(obj, dict):
        err = obj.get("error")
        if isinstance(err, dict):
            message = err.get("message") or err.get("type") or ""
        elif isinstance(err, str):
            message = err
        if not message:
            message = str(obj.get("message") or "")
    if not message:
        message = (body or "").strip()[:300]
    hint = ""
    if status == 401:
        hint = " — API 키가 올바르지 않습니다. ⚙ 설정에서 키를 확인하세요."
    elif status == 403:
        hint = " — 이 키로는 해당 모델을 쓸 수 없습니다."
    elif status == 404:
        hint = " — 모델 이름 또는 Base URL 을 확인하세요."
    elif status == 429:
        hint = " — 요청 한도/잔액을 확인하세요(무료 할당량 소진 가능)."
    return f"HTTP {status}: {message or '(본문 없음)'}{hint}"


class HttpBackend:
    """OpenAI 호환·Anthropic 공통 HTTP 처리를 담당."""

    name = "http"

    def __init__(self, timeout: float = 300):
        self.timeout = float(timeout)

    def _request(self, url: str, data=None, headers=None, method=None):
        merged = {"Content-Type": "application/json"}
        merged.update(headers or {})
        body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
        request = urllib.request.Request(
            url, data=body, headers=merged, method=method or ("POST" if body is not None else "GET")
        )
        try:
            return urllib.request.urlopen(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            raise BackendError(_http_error_text(exc.code, text)) from exc
        except urllib.error.URLError as exc:
            raise BackendError(f"{self.name} 서버에 연결할 수 없습니다 ({url}): {getattr(exc, 'reason', exc)}") from exc
        except (TimeoutError, OSError) as exc:
            raise BackendError(f"{self.name} 응답 시간 초과({self.timeout:.0f}초): {exc}") from exc

    def list_models(self) -> list:
        return []

    def chat_stream(self, model, messages, options=None, cancel=None):
        raise BackendError(f"{self.name}: 지원하지 않는 백엔드입니다.")


class OpenAIClient(HttpBackend):
    """OpenAI 및 OpenAI 호환 API (Groq, OpenRouter, Gemini OpenAI endpoint 등)."""

    name = "OpenAI 호환"

    def __init__(self, base_url: str = DEFAULT_OPENAI_BASE, api_key: str = "", timeout: float = 300):
        super().__init__(timeout)
        self.base_url = (base_url or DEFAULT_OPENAI_BASE).strip().rstrip("/")
        self.api_key = (api_key or "").strip()

    def _headers(self) -> dict:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def list_models(self) -> list:
        with self._request(api_url(self.base_url, "/models"), headers=self._headers(), method="GET") as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        items = payload.get("data") if isinstance(payload, dict) else None
        names = []
        for item in items or []:
            if isinstance(item, dict):
                model_id = item.get("id")
                if isinstance(model_id, str) and model_id.strip():
                    names.append(model_id.strip())
        return sorted(set(names), key=str.lower)

    @staticmethod
    def convert_messages(messages: list) -> list:
        out = []
        for msg in messages:
            role = msg.get("role") or "user"
            if role not in ("system", "user", "assistant"):
                role = "user"
            content = msg.get("content") or ""
            images = msg.get("images") or []
            if images:
                parts = [{"type": "text", "text": content}]
                for b64 in images:
                    parts.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{sniff_image_mime(b64)};base64,{b64}"},
                    })
                out.append({"role": role, "content": parts})
            else:
                out.append({"role": role, "content": content})
        return out

    def chat_stream(self, model, messages, options=None, cancel=None):
        if not model:
            raise BackendError("모델이 선택되지 않았습니다. ⚙ 설정에서 모델을 고르세요.")
        if not self.api_key:
            raise BackendError("API 키가 없습니다. ⚙ 설정 → OpenAI 호환에 키를 입력하세요.")
        options = options or {}
        payload = {
            "model": model,
            "messages": self.convert_messages(messages),
            "stream": True,
            "temperature": float(options.get("temperature", 0.2)),
        }
        if options.get("num_predict"):
            payload["max_tokens"] = int(options["num_predict"])
        url = api_url(self.base_url, "/chat/completions")
        with self._request(url, data=payload, headers=self._headers()) as resp:
            for data in _iter_sse(resp):
                if cancel is not None and cancel.is_set():
                    return
                if data == "[DONE]":
                    return
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                if isinstance(obj, dict) and obj.get("error"):
                    err = obj["error"]
                    text = err.get("message") if isinstance(err, dict) else str(err)
                    raise BackendError(text or "API 오류")
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if isinstance(piece, list):
                    piece = "".join(p.get("text", "") for p in piece if isinstance(p, dict))
                if piece:
                    yield piece


class AnthropicClient(HttpBackend):
    """Claude API (/v1/messages, SSE 스트리밍)."""

    name = "Anthropic"
    API_VERSION = "2023-06-01"

    def __init__(self, base_url: str = DEFAULT_ANTHROPIC_BASE, api_key: str = "", timeout: float = 300):
        super().__init__(timeout)
        self.base_url = (base_url or DEFAULT_ANTHROPIC_BASE).strip().rstrip("/")
        self.api_key = (api_key or "").strip()

    def _headers(self) -> dict:
        return {"x-api-key": self.api_key, "anthropic-version": self.API_VERSION}

    def list_models(self) -> list:
        with self._request(api_url(self.base_url, "/models"), headers=self._headers(), method="GET") as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace") or "{}")
        items = payload.get("data") if isinstance(payload, dict) else None
        names = []
        for item in items or []:
            if isinstance(item, dict):
                model_id = item.get("id")
                if isinstance(model_id, str) and model_id.strip():
                    names.append(model_id.strip())
        return sorted(set(names), key=str.lower)

    @staticmethod
    def convert_messages(messages: list):
        """system 은 최상위 필드로, 나머지는 블록 형식으로. 같은 role 연속은 합친다."""
        system_parts = []
        convo = []
        for msg in messages:
            role = msg.get("role") or "user"
            content = msg.get("content") or ""
            if role == "system":
                if content:
                    system_parts.append(content)
                continue
            if role not in ("user", "assistant"):
                role = "user"
            images = msg.get("images") or [] if role == "user" else []
            if images:
                blocks = [{"type": "text", "text": content or "이미지를 봐 주세요."}]
                for b64 in images:
                    blocks.append({
                        "type": "image",
                        "source": {"type": "base64", "media_type": sniff_image_mime(b64), "data": b64},
                    })
                convo.append({"role": role, "content": blocks})
            else:
                convo.append({"role": role, "content": [{"type": "text", "text": content}]})
        merged = []
        for item in convo:
            if merged and merged[-1]["role"] == item["role"]:
                merged[-1]["content"].extend(item["content"])
            else:
                merged.append({"role": item["role"], "content": list(item["content"])})
        return "\n\n".join(system_parts), merged

    def chat_stream(self, model, messages, options=None, cancel=None):
        if not model:
            raise BackendError("모델이 선택되지 않았습니다. ⚙ 설정에서 모델을 고르세요.")
        if not self.api_key:
            raise BackendError("API 키가 없습니다. ⚙ 설정 → Anthropic Claude 에 키를 입력하세요.")
        options = options or {}
        system, convo = self.convert_messages(messages)
        payload = {
            "model": model,
            "max_tokens": int(options.get("num_predict") or 400),
            "temperature": float(options.get("temperature", 0.2)),
            "stream": True,
            "messages": convo,
        }
        if system:
            payload["system"] = system
        with self._request(api_url(self.base_url, "/messages"), data=payload, headers=self._headers()) as resp:
            for data in _iter_sse(resp):
                if cancel is not None and cancel.is_set():
                    return
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                kind = obj.get("type")
                if kind == "content_block_delta":
                    piece = (obj.get("delta") or {}).get("text")
                    if piece:
                        yield piece
                elif kind == "error":
                    err = obj.get("error") or {}
                    raise BackendError("Anthropic 오류: " + str(err.get("message") or err))
                elif kind == "message_stop":
                    return


def make_backend(cfg: dict):
    """설정(provider)에 맞는 백엔드 객체를 만든다."""
    provider = (cfg.get("provider") or "ollama").lower()
    timeout = float(cfg.get("timeout", 300))
    if provider == "openai":
        return OpenAIClient(cfg.get("openai_base_url"), cfg.get("openai_key"), timeout=timeout)
    if provider == "anthropic":
        return AnthropicClient(cfg.get("anthropic_base_url"), cfg.get("anthropic_key"), timeout=timeout)
    return OllamaClient(cfg.get("ollama_url"), timeout=timeout)



# ---------------------------------------------------------------------------
# 셸 실행
# ---------------------------------------------------------------------------
@dataclass
class CommandResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    duration: float = 0.0

    def display(self, max_chars: int = MAX_OUTPUT_CHARS) -> str:
        head = f"[종료코드 {self.exit_code}" + (" · 시간초과" if self.timed_out else "") + f" · {self.duration:.2f}s]"
        parts = [head]
        out = (self.stdout or "").rstrip()
        err = (self.stderr or "").rstrip()
        if out:
            parts.append("stdout:\n" + out)
        if err:
            parts.append("stderr:\n" + err)
        if not out and not err:
            parts.append("(출력 없음)")
        return truncate_output("\n".join(parts), max_chars)

    def to_model_text(self, command: str, max_chars: int = MAX_MODEL_OUTPUT_CHARS) -> str:
        return truncate_output(f"[명령] {command}\n{self.display(max_chars)}", max_chars)


class ShellRunner:
    def __init__(self, timeout: float = 120.0, cwd: str = None):
        self.timeout = float(timeout)
        self.cwd = cwd

    def run(self, command: str, timeout: float = None) -> CommandResult:
        command = (command or "").strip()
        if not command:
            return CommandResult(2, "", "빈 명령", False, 0.0)
        env = dict(os.environ)
        env.setdefault("PAGER", "cat")
        env.setdefault("GIT_PAGER", "cat")
        env["TERM"] = env.get("TERM") or "dumb"
        started = time.monotonic()
        try:
            proc = subprocess.run(
                command,
                shell=True,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout if timeout is not None else self.timeout,
                cwd=self.cwd,
                env=env,
            )
            return CommandResult(
                exit_code=int(proc.returncode),
                stdout=proc.stdout or "",
                stderr=proc.stderr or "",
                timed_out=False,
                duration=time.monotonic() - started,
            )
        except subprocess.TimeoutExpired as exc:
            out = _as_text(exc.stdout)
            err = _as_text(exc.stderr)
            return CommandResult(
                exit_code=-1,
                stdout=out,
                stderr=(err + f"\n(제한 시간 {timeout if timeout is not None else self.timeout:.0f}초 초과)").strip(),
                timed_out=True,
                duration=time.monotonic() - started,
            )
        except Exception as exc:
            return CommandResult(-1, "", f"{type(exc).__name__}: {exc}", False, time.monotonic() - started)


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


# ---------------------------------------------------------------------------
# 화면 캡처 (scrot / gnome-screenshot / import / grim … 자동 탐지)
# ---------------------------------------------------------------------------
class ScreenCapture:
    """설치된 캡처 도구를 탐지해 현재 화면을 PNG 로 찍는다. GUI·tkinter 없이 동작한다."""

    def __init__(self, runner=None, which=None, out_dir=None, timeout: float = 20.0):
        self._runner = runner          # 테스트 주입용: cmd(list) -> (code, stderr)
        self._which = which            # 테스트 주입용: name -> 경로 또는 None
        self._out_dir = Path(out_dir) if out_dir else (Path(tempfile.gettempdir()) / "ai-bar")
        self.timeout = float(timeout)

    def tools(self) -> list[str]:
        return gui_tool_status(self._which)["capture"]

    def command_for(self, tool: str, path: str) -> list[str]:
        for name, template in CAPTURE_TOOLS:
            if name == tool:
                return [part.replace("{path}", path) for part in template]
        raise ValueError(f"알 수 없는 캡처 도구: {tool}")

    def _run(self, cmd: list[str]):
        if self._runner is not None:
            return self._runner(cmd)
        env = dict(os.environ)
        if not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
            env["DISPLAY"] = ":0"
        try:
            proc = subprocess.run(
                cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout, env=env,
            )
            message = (proc.stderr or proc.stdout or "").strip()
            return int(proc.returncode), message
        except FileNotFoundError as exc:
            return 127, str(exc)
        except subprocess.TimeoutExpired:
            return -1, f"화면 캡처 시간 초과({self.timeout:.0f}초)"
        except Exception as exc:
            return -1, f"{type(exc).__name__}: {exc}"

    def capture(self, path: str = None) -> dict:
        """{'ok': True, 'path', 'tool', 'bytes', 'b64'} 또는 {'ok': False, 'error', 'hint'}"""
        tools = self.tools()
        if not tools:
            return {"ok": False, "error": "사용할 수 있는 화면 캡처 도구가 없습니다.", "hint": CAPTURE_INSTALL_HINT}
        if not path:
            try:
                self._out_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = str(self._out_dir / f"screen-{stamp}-{os.getpid()}.png")
        errors = []
        for tool in tools:
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass
            try:
                code, message = self._run(self.command_for(tool, path))
            except Exception as exc:
                errors.append(f"{tool}: {exc}")
                continue
            if code == 0 and os.path.isfile(path) and os.path.getsize(path) > 0:
                try:
                    raw = Path(path).read_bytes()
                except OSError as exc:
                    errors.append(f"{tool}: {exc}")
                    continue
                return {
                    "ok": True, "path": path, "tool": tool, "bytes": len(raw),
                    "b64": base64.b64encode(raw).decode("ascii"),
                }
            errors.append(f"{tool}: {message or f'exit {code}'}")
        return {"ok": False, "error": "; ".join(errors) or "화면 캡처 실패", "hint": CAPTURE_INSTALL_HINT}


# ---------------------------------------------------------------------------
# 대화 세션 (프롬프트 조립 + 명령 실행 루프) — tkinter 없음
# ---------------------------------------------------------------------------
class Session:
    """이벤트 제너레이터로 GUI와 분리된 대화/명령 실행 루프.

    이벤트: user, delta, done, pending, exec_start, exec_done, limit, error, cancelled,
            note, screenshot_start, screenshot_done, screenshot_failed, screenshot_limit
    """

    def __init__(self, client, runner, model: str = "", auto_exec: bool = False,
                 max_runs: int = 3, history_limit: int = 8, options: dict = None,
                 max_text_chars: int = 2000, gui_control: bool = False, screen_size=None,
                 capture=None, max_screenshots: int = 2):
        self.client = client
        self.runner = runner
        self.model = model if model is not None else ""
        self.auto_exec = bool(auto_exec)
        self.max_runs = max(1, int(max_runs or 3))
        self.history_limit = max(2, int(history_limit or 8))
        self.options = dict(options or {})
        self.max_text_chars = int(max_text_chars or 2000)
        self.gui_control = bool(gui_control)
        self.screen_size = screen_size
        self.capture = capture
        self.max_screenshots = max(0, int(max_screenshots if max_screenshots is not None else 2))
        self.messages: list[dict] = []

    # --- 대화 기록 ---------------------------------------------------------
    def reset(self):
        self.messages = []

    def append_user(self, content: str, images=None):
        msg = {"role": "user", "content": content or ""}
        if images:
            msg["images"] = list(images)
        self.messages.append(msg)
        self._trim()

    def append_assistant(self, text: str):
        self.messages.append({"role": "assistant", "content": text or ""})

    def append_result(self, command: str, result: CommandResult):
        content = result.to_model_text(command)
        self.messages.append({
            "role": "user",
            "content": "[명령 실행 결과]\n" + content + "\n\n다음 단계가 필요하면 ```bash 블록으로, 아니면 1문장으로 요약해.",
        })
        self._trim()

    def append_screenshot(self, shot: dict = None, error: str = "", hint: str = ""):
        """[SCREENSHOT] 요청 결과를 모델의 다음 턴에 넣는다(성공: images 배열, 실패: 텍스트 안내)."""
        if shot and shot.get("b64"):
            self.messages.append({
                "role": "user",
                "content": "[화면 캡처] 방금 찍은 현재 화면이다. 화면을 보고 다음 클릭/입력을 정해라.",
                "images": [shot["b64"]],
            })
        else:
            body = f"[화면 캡처 실패] {error or '이유 없음'}"
            if hint:
                body += "\n" + hint
            body += "\n화면 없이 확인할 수 있는 방법을 쓰거나 사용자에게 물어라."
            self.messages.append({"role": "user", "content": body})
        self._trim()

    def _trim(self):
        limit = max(2, self.history_limit)
        if len(self.messages) > limit:
            self.messages = self.messages[-limit:]
        while len(self.messages) > 1 and self.messages[0].get("role") != "user":
            self.messages.pop(0)

    def payload_messages(self) -> list[dict]:
        """시스템 프롬프트 + 최근 기록. 마지막 메시지가 아니면 images 를 떼어 컨텍스트를 아낀다."""
        msgs = []
        last = len(self.messages) - 1
        for idx, msg in enumerate(self.messages):
            item = dict(msg)
            if idx != last and item.get("images"):
                item.pop("images", None)
                if not item.get("content"):
                    item["content"] = "(이미지 생략)"
            msgs.append(item)
        return [{"role": "system", "content": self.system_prompt()}] + msgs

    def system_prompt(self) -> str:
        """GUI 제어가 꺼져 있으면 초경량 프롬프트 그대로, 켜졌을 때만 짧은 안내를 더한다."""
        return build_system_prompt(self.gui_control, self.screen_size, self.max_screenshots)

    # --- 실행 흐름 ---------------------------------------------------------
    def run_turn(self, content: str, cancel=None, images=None, display=None):
        self.append_user(content, images=images)
        yield {"type": "user", "text": display if display is not None else content}
        yield from self._converse(cancel, allow_exec=self.auto_exec, runs_left=self.max_runs,
                                  shots_left=self.max_screenshots)

    def run_command(self, command: str, cancel=None):
        """사용자가 ▶ 실행 버튼을 누른 경우: 실행 후 모델에 결과를 보내 요약만 받는다."""
        if cancel is not None and cancel.is_set():
            yield {"type": "cancelled"}
            return
        yield {"type": "exec_start", "command": command}
        result = self.runner.run(command)
        yield {"type": "exec_done", "command": command, "result": result}
        self.append_result(command, result)
        yield from self._converse(cancel, allow_exec=False, runs_left=0, shots_left=self.max_screenshots)

    def _converse(self, cancel, allow_exec: bool, runs_left: int, shots_left: int = 0):
        while True:
            if cancel is not None and cancel.is_set():
                yield {"type": "cancelled"}
                return
            full = ""
            stream = None
            try:
                stream = self.client.chat_stream(
                    self.model, self.payload_messages(), options=self.options, cancel=cancel
                )
                for piece in stream:
                    if cancel is not None and cancel.is_set():
                        break
                    full += piece
                    yield {"type": "delta", "text": piece}
            except BackendError as exc:
                if full.strip():
                    self.append_assistant(full)
                yield {"type": "error", "text": str(exc)}
                return
            except Exception as exc:  # 예상 못 한 오류도 앱을 죽이지 않는다
                if full.strip():
                    self.append_assistant(full)
                yield {"type": "error", "text": f"{type(exc).__name__}: {exc}"}
                return
            finally:
                if stream is not None and cancel is not None and cancel.is_set():
                    try:
                        stream.close()
                    except Exception:
                        pass
            if cancel is not None and cancel.is_set():
                if full.strip():
                    self.append_assistant(full)
                yield {"type": "cancelled"}
                return
            if not full.strip():
                yield {"type": "error", "text": "모델이 빈 응답을 보냈습니다. 모델 선택/설정을 확인하세요."}
                return
            self.append_assistant(full)
            yield {"type": "done", "text": full}

            commands = extract_commands(full)
            executed_command = False
            if commands:
                if not allow_exec:
                    yield {"type": "pending", "commands": commands}
                    return
                while commands:
                    if cancel is not None and cancel.is_set():
                        yield {"type": "cancelled"}
                        return
                    if runs_left <= 0:
                        yield {"type": "limit", "commands": commands}
                        return
                    command = commands.pop(0)
                    runs_left -= 1
                    executed_command = True
                    yield {"type": "exec_start", "command": command}
                    result = self.runner.run(command)
                    yield {"type": "exec_done", "command": command, "result": result}
                    self.append_result(command, result)

            # --- GUI 화면 제어: [SCREENSHOT] 요청 → 캡처해 다음 턴에 images 로 첨부 ---
            if not wants_screenshot(full):
                if executed_command:
                    continue  # 실행 결과를 모델에 보내 다음 턴(요약)을 받는다
                return
            if not self.gui_control:
                yield {"type": "note", "text": "화면 제어가 꺼져 있어 [SCREENSHOT] 을 무시했습니다. 상단 🖥️ 를 켜면 AI가 화면을 볼 수 있습니다."}
                return
            if self.capture is None:
                yield {"type": "screenshot_failed", "text": "화면 캡처가 준비되지 않았습니다.", "hint": CAPTURE_INSTALL_HINT}
                return
            if shots_left <= 0:
                yield {"type": "screenshot_limit", "text": "화면 캡처 한도에 도달했습니다."}
                return
            if cancel is not None and cancel.is_set():
                yield {"type": "cancelled"}
                return
            yield {"type": "screenshot_start"}
            shot = self.capture.capture()
            shots_left -= 1
            if cancel is not None and cancel.is_set():
                yield {"type": "cancelled"}
                return
            if shot.get("ok"):
                yield {"type": "screenshot_done", "path": shot.get("path"), "tool": shot.get("tool")}
                self.append_screenshot(shot)
            else:
                hint = shot.get("hint") or CAPTURE_INSTALL_HINT
                yield {"type": "screenshot_failed", "text": shot.get("error") or "알 수 없는 오류", "hint": hint}
                self.append_screenshot(None, error=shot.get("error") or "", hint=hint)
            continue  # 캡처 이미지/실패 안내를 모델에 보내 다음 턴을 받는다


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def _pick_font(root, size: int = 10, mono: bool = False):
    try:
        families = set(tkfont.families(root))
    except Exception:
        families = set()
    candidates = (
        ["DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono CJK KR", "NanumGothicCoding"]
        if mono else
        ["Noto Sans CJK KR", "Noto Sans KR", "NanumGothic", "Malgun Gothic", "DejaVu Sans"]
    )
    for name in candidates:
        if name in families:
            return (name, size)
    return ("TkFixedFont" if mono else "TkDefaultFont", size)


class AIBarApp:
    def __init__(self, root, cfg: dict):
        self.root = root
        self.cfg = dict(DEFAULT_CONFIG)
        self.cfg.update(cfg or {})
        self.cfg = normalize_config(self.cfg)
        self.backend = make_backend(self.cfg)
        self.runner = ShellRunner(timeout=float(self.cfg.get("command_timeout", 120)))
        self.capture = ScreenCapture()
        self.screen_size = None
        self.session = Session(
            self.backend, self.runner,
            model=active_model(self.cfg),
            auto_exec=bool(self.cfg.get("auto_exec")),
            max_runs=int(self.cfg.get("max_auto_runs", 3)),
            history_limit=int(self.cfg.get("history_limit", 8)),
            options=build_options(int(self.cfg.get("num_ctx", 2048)), int(self.cfg.get("num_predict", 400))),
            max_text_chars=int(self.cfg.get("max_attach_chars", 2000)),
            gui_control=bool(self.cfg.get("gui_control")),
            screen_size=None,
            capture=self.capture,
            max_screenshots=int(self.cfg.get("max_screenshots", 2)),
        )
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.busy = False
        self.attachments: list[dict] = []
        self.model_cache: list[str] = []
        self._ai_open = False
        self._drag = None

        self._build()
        self._place()
        self._welcome()
        self._update_model_labels()
        self._poll()
        self._boot()

    # --- 화면 구성 ---------------------------------------------------------
    def _build(self):
        root = self.root
        root.configure(bg=BG)
        self.font_ui = _pick_font(root, 10)
        self.font_small = _pick_font(root, 9)
        self.font_tiny = _pick_font(root, 8)
        self.font_mono = _pick_font(root, 9, mono=True)
        self.font_mono_sm = _pick_font(root, 8, mono=True)

        # ── 상단 바 ────────────────────────────────────────────────────────
        top = tk.Frame(root, bg=PANEL, height=34)
        top.pack(side="top", fill="x")
        top.pack_propagate(False)
        self.topbar = top

        def small_btn(parent, text, command, width=2):
            return tk.Button(
                parent, text=text, command=command, bg=PANEL, fg=FG,
                activebackground=ACCENT, activeforeground="white",
                relief="flat", bd=0, padx=4, width=width, cursor="hand2",
                highlightthickness=0, font=self.font_ui,
            )

        self.close_btn = small_btn(top, "✕", self._on_close, width=1)
        self.close_btn.pack(side="right", padx=(0, 4))
        self.new_btn = small_btn(top, "＋", self._on_new_chat, width=1)
        self.new_btn.pack(side="right")
        self.settings_btn = small_btn(top, "⚙", self._open_settings, width=1)
        self.settings_btn.pack(side="right")

        self.top_var = tk.BooleanVar(value=bool(self.cfg.get("always_on_top", True)))
        self.top_check = tk.Checkbutton(
            top, text="항상 위", variable=self.top_var, command=self._toggle_topmost,
            bg=PANEL, fg=MUTED, selectcolor=PANEL, activebackground=PANEL,
            activeforeground=FG, bd=0, highlightthickness=0, font=self.font_small,
        )
        self.top_check.pack(side="right", padx=(0, 2))

        # 🖥️ 화면 제어(GUI) 빠른 토글 — 켜면 프롬프트에 스크린샷·xdotool 안내가 붙는다
        self.gui_var = tk.BooleanVar(value=bool(self.cfg.get("gui_control")))
        self.gui_check = tk.Checkbutton(
            top, text="🖥️", variable=self.gui_var, command=self._toggle_gui_control,
            bg=PANEL, fg=(ACCENT if self.cfg.get("gui_control") else MUTED),
            selectcolor=PANEL, activebackground=PANEL, activeforeground=FG,
            bd=0, highlightthickness=0, font=self.font_small,
        )
        self.gui_check.pack(side="right", padx=(0, 2))

        self.model_label = tk.Label(
            top, text="", bg=PANEL, fg=FG, font=self.font_ui, anchor="w", padx=0
        )
        self.model_label.pack(side="left", fill="x", expand=True, padx=(10, 4))

        # ── 맨 아래: 아주 작은 모델 표시 바 ────────────────────────────────
        bar = tk.Frame(root, bg=PANEL_DARK)
        bar.pack(side="bottom", fill="x")
        self.bottombar = bar
        self.bottom_label = tk.Label(
            bar, text="🤖 -", bg=PANEL_DARK, fg=MUTED, font=self.font_tiny, anchor="w"
        )
        self.bottom_label.pack(side="left", padx=(10, 2), pady=1)
        self.model_btn = tk.Button(
            bar, text="▾", command=self._on_model_button, bg=PANEL_DARK, fg=MUTED,
            activebackground=PANEL_DARK, activeforeground=FG, relief="flat", bd=0,
            padx=4, cursor="hand2", highlightthickness=0, font=self.font_tiny,
        )
        self.model_btn.pack(side="left")
        tk.Label(
            bar, text=f"v{APP_VERSION}", bg=PANEL_DARK, fg=MUTED, font=self.font_tiny
        ).pack(side="right", padx=8)

        # ── 입력 영역(첨부 칩 + 입력창 + 버튼) ─────────────────────────────
        composer = tk.Frame(root, bg=PANEL)
        composer.pack(side="bottom", fill="x")
        self.composer = composer

        self.chips = tk.Frame(composer, bg=PANEL)
        self.input = tk.Text(
            composer, height=3, bg=INPUT_BG, fg=FG, bd=0, highlightthickness=0,
            wrap="word", font=self.font_ui, padx=8, pady=6, insertbackground=FG,
            undo=True,
        )
        self.input.pack(side="top", fill="x", padx=6, pady=(6, 4))
        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<Shift-Return>", lambda e: None)
        self.input.bind("<Control-Return>", lambda e: (self._on_send(), "break")[1])
        # 포커스 보강: overrideredirect(True) 바 형태에서는 창 관리자가 키보드 포커스를
        # 주지 않아 입력창에 글자가 안 들어간다(한글 IME 포함). 입력창이나 창 안을
        # 누를 때마다 창과 입력창에 포커스를 강제로 준다.
        self.input.bind("<Button-1>", self._on_input_click, add="+")
        root.bind("<Button-1>", self._on_window_click, add="+")

        row = tk.Frame(composer, bg=PANEL)
        row.pack(side="top", fill="x", padx=6, pady=(0, 6))
        self.attach_btn = tk.Button(
            row, text="📎", command=self._on_attach, bg=PANEL, fg=FG,
            activebackground=PANEL, activeforeground=ACCENT, relief="flat", bd=0,
            padx=6, cursor="hand2", highlightthickness=0, font=self.font_ui,
        )
        self.attach_btn.pack(side="left")
        self.shot_btn = tk.Button(
            row, text="📷", command=self._on_screenshot, bg=PANEL, fg=FG,
            activebackground=PANEL, activeforeground=ACCENT, relief="flat", bd=0,
            padx=4, cursor="hand2", highlightthickness=0, font=self.font_ui,
        )
        self.shot_btn.pack(side="left", padx=(2, 0))
        self.status_label = tk.Label(
            row, text="대기", bg=PANEL, fg=MUTED, font=self.font_small, anchor="w"
        )
        self.status_label.pack(side="left", padx=(4, 0))

        self.send_btn = tk.Button(
            row, text="전송 ⏎", command=self._on_send, bg=ACCENT, fg="white",
            activebackground="#2f6ae0", activeforeground="white", relief="flat", bd=0,
            padx=10, cursor="hand2", highlightthickness=0, font=self.font_small,
        )
        self.send_btn.pack(side="right")
        self.stop_btn = tk.Button(
            row, text="■ 중지", command=self._on_stop, bg="#3a3f47", fg=FG,
            activebackground="#4a505a", activeforeground=FG, relief="flat", bd=0,
            padx=8, cursor="hand2", highlightthickness=0, font=self.font_small,
            state="disabled",
        )
        self.stop_btn.pack(side="right", padx=(0, 6))

        # ── 채팅 영역 ──────────────────────────────────────────────────────
        body = tk.Frame(root, bg=BG)
        body.pack(side="top", fill="both", expand=True)
        self.chat = tk.Text(
            body, bg=BG, fg=FG, bd=0, highlightthickness=0, wrap="word",
            font=self.font_ui, padx=8, pady=6, insertbackground=FG,
            spacing1=1, spacing3=3, state="disabled", cursor="arrow",
        )
        scroll = tk.Scrollbar(body, command=self.chat.yview, width=8, bd=0,
                              bg=PANEL, troughcolor=BG, activebackground="#4a505a")
        self.chat.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.chat.pack(side="left", fill="both", expand=True)

        self.chat.tag_configure("user", foreground=USER_FG, background=USER_BG,
                                lmargin1=8, lmargin2=8, rmargin=8, spacing1=6, spacing3=6)
        self.chat.tag_configure("ai", foreground=FG, lmargin1=8, lmargin2=8, rmargin=8)
        self.chat.tag_configure("cmd", foreground=CMD_FG, background=CMD_BG,
                                font=self.font_mono, lmargin1=12, lmargin2=12, rmargin=8,
                                spacing1=4, spacing3=4)
        self.chat.tag_configure("out", foreground=OUT_FG, background=OUT_BG,
                                font=self.font_mono_sm, lmargin1=14, lmargin2=14, rmargin=8)
        self.chat.tag_configure("err", foreground=ERR_FG, background=OUT_BG,
                                font=self.font_mono_sm, lmargin1=14, lmargin2=14, rmargin=8)
        self.chat.tag_configure("note", foreground=MUTED, font=self.font_small,
                                lmargin1=8, lmargin2=8, rmargin=8, spacing1=2, spacing3=2)

        self.menu = tk.Menu(root, tearoff=0, bg=PANEL, fg=FG,
                            activebackground=ACCENT, activeforeground="white")
        self.menu.add_command(label="선택 복사", command=self._copy_selection)
        self.menu.add_command(label="전체 복사", command=self._copy_all)
        self.menu.add_separator()
        self.menu.add_command(label="새 대화", command=self._on_new_chat)
        self.chat.bind("<Button-3>", self._show_menu)

        # 창 이동(제목표시줄 없음)
        for widget in (top, self.model_label):
            widget.bind("<Button-1>", self._start_move)
            widget.bind("<B1-Motion>", self._on_move)

        self._render_chips()

    def _place(self):
        try:
            width = int(self.cfg.get("width") or 380)
        except Exception:
            width = 380
        self.cfg["width"] = width
        if as_bool(self.cfg.get("borderless"), False):
            try:
                self.root.overrideredirect(True)
            except Exception:
                pass
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        try:
            self.screen_size = (int(sw), int(sh))
        except Exception:
            self.screen_size = None
        self.session.screen_size = self.screen_size
        self.root.geometry(f"{width}x{sh}+{max(0, sw - width)}+0")
        self._apply_topmost()
        try:
            self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        except Exception:
            pass
        try:
            self.input.focus_set()
        except Exception:
            pass
        if as_bool(self.cfg.get("borderless"), False):
            # 제목표시줄 없는 창은 WM 이 포커스를 주지 않으므로, 창이 뜬 뒤 한 번 더 준다.
            try:
                self.root.after(200, self._focus_input)
            except Exception:
                pass

    def _welcome(self):
        self._append("\n🤖 AI Bar\n", "note")
        self._append(
            "오른쪽 바 채팅으로 리눅스를 조작합니다. ⚙ 설정에서 백엔드(Ollama/OpenAI 호환/Claude)와 모델을 고르세요.\n"
            "Enter 전송 · Shift+Enter 줄바꿈 · 📎 사진/파일 첨부 · 📷 현재 화면 캡처 첨부 · 맨 아래 ▾ 로 모델 즉시 변경\n"
            "🖥️ 화면 제어를 켜면 AI가 [SCREENSHOT]으로 화면을 보고 xdotool/wmctrl 로 클릭·입력할 수 있습니다.\n"
            "예) \"디스크 용량 확인해줘\"  \"10MB 넘는 파일 찾아줘\"  \"이 폴더 최근 커밋 보여줘\"\n",
            "note",
        )

    # --- 작은 유틸 --------------------------------------------------------
    def _append(self, text: str, tag=None):
        try:
            self.chat.configure(state="normal")
            self.chat.insert("end", text, tag or ())
            self.chat.configure(state="disabled")
            self.chat.see("end")
        except Exception:
            pass

    def _set_status(self, text: str, color: str = MUTED):
        try:
            self.status_label.configure(text=text, fg=color)
        except Exception:
            pass

    def _set_busy(self, busy: bool):
        self.busy = busy
        try:
            self.send_btn.configure(state="disabled" if busy else "normal")
            self.stop_btn.configure(state="normal" if busy else "disabled")
        except Exception:
            pass
        if not busy:
            self._set_status("대기")

    # --- 키보드 포커스 보강 (제목표시줄 없는 창 대응) ---------------------
    def _force_focus(self, widget=None):
        """창에 키보드 포커스를 강제로 주고, 위젯이 있으면 그 위젯에 포커스를 둔다."""
        try:
            self.root.focus_force()
        except Exception:
            pass
        if widget is not None:
            try:
                widget.focus_set()
            except Exception:
                pass

    def _focus_input(self):
        self._force_focus(self.input)

    def _on_input_click(self, event=None):
        """입력창 클릭 → 창·입력창 포커스를 확실히 준다(입력이 막히는 문제 대응)."""
        self._force_focus(self.input)
        return None

    def _on_window_click(self, event=None):
        """바 안 아무 곳이나 클릭 → 창 포커스를 잡고 입력창에 커서를 둔다(클릭 후 바로 타이핑)."""
        self._force_focus(self.input)
        return None

    def _update_model_labels(self):
        provider = self.cfg.get("provider") or "ollama"
        model = active_model(self.cfg)
        short = model if len(model) <= 26 else model[:25] + "…"
        try:
            self.model_label.configure(text=(short or "모델 없음 — ⚙ 설정"))
            self.bottom_label.configure(text=f"🤖 {provider} · {short or '모델 없음'}")
        except Exception:
            pass

    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.cfg.get("always_on_top", True)))
        except Exception:
            pass

    # --- 창 이동 / 닫기 ---------------------------------------------------
    def _start_move(self, event):
        try:
            self._drag = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())
        except Exception:
            self._drag = None

    def _on_move(self, event):
        if not self._drag:
            return
        x = event.x_root - self._drag[0]
        y = event.y_root - self._drag[1]
        try:
            self.root.geometry(f"+{x}+{y}")
        except Exception:
            pass

    def _show_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        except Exception:
            pass

    def _copy_selection(self):
        try:
            text = self.chat.get("sel.first", "sel.last")
        except Exception:
            return
        self._clipboard(text)

    def _copy_all(self):
        try:
            text = self.chat.get("1.0", "end-1c")
        except Exception:
            return
        self._clipboard(text)

    def _clipboard(self, text: str):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
        except Exception:
            pass

    def _on_close(self):
        try:
            save_config(self.cfg)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # --- 모델 / 공급자 ---------------------------------------------------
    def _boot(self):
        """모델이 정해져 있지 않으면 현재 공급자의 모델 목록을 받아 하나 고른다."""
        if active_model(self.cfg):
            return
        self._append("모델 목록을 불러오는 중…\n", "note")

        def work():
            try:
                names = self.backend.list_models()
            except BackendError as exc:
                self.events.put({"type": "error", "text": str(exc)})
                return
            self.events.put({"type": "models", "names": names, "auto_pick": True})

        threading.Thread(target=work, daemon=True).start()

    def _handle_models(self, names, auto_pick=False):
        self.model_cache = names or []
        provider = self.cfg.get("provider") or "ollama"
        if not self.model_cache:
            if provider == "ollama":
                self._append("설치된 Ollama 모델이 없습니다. (인터넷 테더링 후 `ollama pull qwen2.5-coder:1.5b`)\n", "note")
            else:
                self._append(f"{provider} 모델 목록을 받지 못했습니다. ⚙ 설정에서 모델명을 직접 입력하세요.\n", "note")
            return
        if auto_pick and not active_model(self.cfg):
            self._set_model(self.model_cache[0], announce=False)
            self._append(f"모델 자동 선택: {self.model_cache[0]}\n", "note")

    def _set_model(self, name: str, announce: bool = True):
        name = (name or "").strip()
        if not name:
            return
        set_active_model(self.cfg, name)
        self.session.model = name
        self._update_model_labels()
        save_config(self.cfg)
        if announce:
            self._append(f"\n모델 변경 → {self.cfg.get('provider')} / {name}\n", "note")

    def _set_provider(self, provider: str, announce: bool = True):
        provider = (provider or "").lower()
        if provider not in PROVIDERS or provider == self.cfg.get("provider"):
            return
        self.cfg["provider"] = provider
        self.backend = make_backend(self.cfg)
        self.session.client = self.backend
        self.session.model = active_model(self.cfg)
        self.model_cache = []
        self._update_model_labels()
        save_config(self.cfg)
        if announce:
            self._append(f"\n공급자 변경 → {PROVIDER_LABELS.get(provider, provider)}\n", "note")

    def _on_model_button(self):
        """맨 아래 ▾ : 공급자/모델을 바로 바꾸는 메뉴를 띄운다."""
        try:
            x = self.model_btn.winfo_rootx()
            y = self.model_btn.winfo_rooty() - 20
        except Exception:
            x = y = 0
        if self.model_cache:
            self._show_model_menu(self.model_cache, x, y)
            return
        self._set_status("모델 목록 불러오는 중…")
        pos = (x, y)
        provider = self.cfg.get("provider") or "ollama"

        def work():
            try:
                names = self.backend.list_models()
            except BackendError:
                names = []  # 메뉴는 열어 주고 모델명은 설정에서 입력하게 한다
            self.events.put({"type": "model_menu", "names": names, "x": pos[0], "y": pos[1],
                             "provider": provider})

        threading.Thread(target=work, daemon=True).start()

    def _show_model_menu(self, names, x: int, y: int):
        menu = tk.Menu(self.root, tearoff=0, bg=PANEL, fg=FG,
                       activebackground=ACCENT, activeforeground="white", font=self.font_small)
        current_provider = self.cfg.get("provider") or "ollama"
        for provider in PROVIDERS:
            mark = "● " if provider == current_provider else "   "
            menu.add_command(label=mark + PROVIDER_LABELS.get(provider, provider),
                             command=lambda p=provider: self._set_provider(p))
        menu.add_separator()
        current = active_model(self.cfg)
        if not names:
            menu.add_command(label=f"({current_provider} 모델 목록 없음)", state="disabled")
        else:
            for name in names:
                mark = "● " if name == current else "   "
                menu.add_command(label=mark + name, command=lambda n=name: self._set_model(n))
        menu.add_separator()
        menu.add_command(label="⚙ 설정 열기…", command=self._open_settings)
        try:
            menu.tk_popup(int(x), int(y))
        except Exception:
            pass

    def _toggle_topmost(self):
        self.cfg["always_on_top"] = bool(self.top_var.get())
        self._apply_topmost()
        save_config(self.cfg)

    # --- 🖥️ 화면 제어(GUI) ---------------------------------------------
    def _toggle_gui_control(self):
        on = bool(self.gui_var.get())
        self.cfg["gui_control"] = on
        self.session.gui_control = on
        self.session.max_screenshots = max(0, int(self.cfg.get("max_screenshots", 2)))
        self.session.capture = self.capture
        self._refresh_gui_controls()
        save_config(self.cfg)
        if not on:
            self._append("\n🖥️ 화면 제어 OFF — 초경량 프롬프트(≈130토큰)로 돌아갑니다.\n", "note")
            return
        lines = ["🖥️ 화면 제어 ON — 프롬프트에 [SCREENSHOT]·xdotool/wmctrl 안내 3줄을 더했습니다."]
        status = gui_tool_status()
        if not status["capture"]:
            lines.append("· 캡처 도구 없음: " + CAPTURE_INSTALL_HINT)
        else:
            lines.append("· 캡처 도구: " + ", ".join(status["capture"]))
        missing = [name for name in GUI_TOOLS if not status.get(name)]
        if missing:
            lines.append(f"· 제어 도구 없음({', '.join(missing)}): " + GUI_TOOLS_INSTALL_HINT)
        if looks_like_vision_model(self.session.model) is False:
            lines.append(f"· 현재 모델({self.session.model})은 화면을 볼 수 없습니다. llava·gemma3·qwen2.5vl 같은 비전 모델로 바꾸세요.")
        self._append("\n" + "\n".join(lines) + "\n", "note")

    def _refresh_gui_controls(self):
        on = bool(self.cfg.get("gui_control"))
        try:
            self.gui_var.set(on)
            self.gui_check.configure(fg=ACCENT if on else MUTED)
        except Exception:
            pass

    # --- 첨부 ------------------------------------------------------------
    def _on_attach(self):
        if len(self.attachments) >= MAX_ATTACHMENTS:
            self._append(f"\n첨부는 최대 {MAX_ATTACHMENTS}개까지 가능합니다.\n", "note")
            return
        try:
            path = filedialog.askopenfilename(
                title="사진 또는 파일 첨부",
                filetypes=[
                    ("이미지", "*.png *.jpg *.jpeg *.webp *.gif"),
                    ("텍스트/코드", "*.txt *.md *.py *.sh *.json *.yaml *.yml *.toml *.ini *.conf *.cfg *.log *.csv *.c *.h *.cpp *.js *.ts *.html *.css"),
                    ("모든 파일", "*"),
                ],
            )
        except Exception as exc:
            self._append(f"\n파일 선택 창을 열 수 없습니다: {exc}\n", "note")
            return
        if not path:
            return
        try:
            att = load_attachment(path, int(self.cfg.get("max_attach_chars", 2000)))
        except Exception as exc:
            self._append(f"\n첨부 실패: {exc}\n", "err")
            return
        if any(a.get("path") == att.get("path") for a in self.attachments):
            self._append("\n이미 첨부된 파일입니다.\n", "note")
            return
        self.attachments.append(att)
        self._render_chips()

    def _remove_attachment(self, index: int):
        try:
            self.attachments.pop(index)
        except IndexError:
            pass
        self._render_chips()

    def _on_screenshot(self):
        """📷 — 현재 화면을 찍어 바로 첨부한다(사용자 원클릭)."""
        if len(self.attachments) >= MAX_ATTACHMENTS:
            self._append(f"\n첨부는 최대 {MAX_ATTACHMENTS}개까지 가능합니다.\n", "note")
            return
        self._set_status("📷 화면 캡처 중…")
        shot = self.capture.capture()
        if not shot.get("ok"):
            self._append(f"\n📷 화면 캡처 실패: {shot.get('error')}\n{shot.get('hint') or CAPTURE_INSTALL_HINT}\n", "err")
            self._set_status("대기")
            return
        try:
            att = load_attachment(shot["path"], int(self.cfg.get("max_attach_chars", 2000)))
        except Exception as exc:
            self._append(f"\n📷 캡처한 파일을 읽을 수 없습니다: {exc}\n", "err")
            self._set_status("대기")
            return
        if any(a.get("path") == att.get("path") for a in self.attachments):
            self._append("\n이미 첨부된 화면입니다.\n", "note")
            self._set_status("대기")
            return
        self.attachments.append(att)
        self._render_chips()
        self._set_status("📷 첨부됨")
        self._append(f"\n📷 현재 화면을 첨부했습니다 ({shot.get('tool')}, {human_size(shot.get('bytes', 0))})\n", "note")

    def _render_chips(self):
        try:
            for child in self.chips.winfo_children():
                child.destroy()
        except Exception:
            return
        if not self.attachments:
            try:
                self.chips.pack_forget()
            except Exception:
                pass
            return
        for idx, att in enumerate(self.attachments):
            chip = tk.Frame(self.chips, bg="#2f343c")
            icon = "🖼" if att.get("kind") == "image" else "📄"
            name = att.get("name", "첨부")
            label_text = f"{icon} {name if len(name) <= 20 else name[:19] + '…'}"
            if att.get("kind") != "image":
                label_text += f" · {human_size(att.get('size', 0))}"
            tk.Label(chip, text=label_text, bg="#2f343c", fg=FG, font=self.font_small).pack(side="left", padx=(4, 0))
            tk.Button(
                chip, text="✕", command=lambda i=idx: self._remove_attachment(i),
                bg="#2f343c", fg=MUTED, activebackground="#2f343c", activeforeground=ERR_FG,
                relief="flat", bd=0, padx=4, cursor="hand2", highlightthickness=0,
                font=self.font_small,
            ).pack(side="left")
            chip.pack(side="left", padx=(0, 4), pady=2)
        try:
            self.chips.pack(side="top", fill="x", padx=6, pady=(6, 0), before=self.input)
        except Exception:
            try:
                self.chips.pack(side="top", fill="x", padx=6, pady=(6, 0))
            except Exception:
                pass

    # --- 전송/중지 -------------------------------------------------------
    def _on_enter(self, event=None):
        try:
            shift = bool(event.state & 0x0001) if event is not None else False
        except Exception:
            shift = False
        if shift:
            return None  # 줄바꿈
        self._on_send()
        return "break"

    def _on_send(self):
        if self.busy:
            return "break"
        text = self.input.get("1.0", "end").strip()
        attachments = list(self.attachments)
        if not text and not attachments:
            return "break"
        if not self.session.model:
            self._append("\n⚙ 설정에서 사용할 모델을 먼저 선택하세요.\n", "note")
            self._open_settings()
            return "break"
        content, images, display = build_user_message(
            text, attachments, int(self.cfg.get("max_attach_chars", 2000))
        )
        self.input.delete("1.0", "end")
        self.attachments = []
        self._render_chips()
        self._start(lambda cancel: self.session.run_turn(content, cancel, images=images, display=display))
        return "break"

    def _on_stop(self):
        if not self.busy:
            return
        self.cancel.set()
        self._append("\n⏹ 중지 요청…\n", "note")

    def _start(self, factory):
        if self.busy:
            return
        self.cancel = threading.Event()
        self._set_busy(True)
        self._set_status("생성 중…")
        cancel = self.cancel

        def run():
            try:
                for event in factory(cancel):
                    self.events.put(event)
            except Exception as exc:
                self.events.put({"type": "error", "text": f"내부 오류: {type(exc).__name__}: {exc}"})
            finally:
                self.events.put({"type": "idle"})

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def _run_manual(self, command: str):
        if self.busy:
            self._append("\n지금은 다른 작업 중입니다. 끝난 뒤 실행하세요.\n", "note")
            return
        self._start(lambda cancel: self.session.run_command(command, cancel))

    # --- 이벤트 루프 -----------------------------------------------------
    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                try:
                    self._handle(event)
                except Exception as exc:
                    self._append(f"\n(표시 오류: {exc})\n", "note")
        except queue.Empty:
            pass
        try:
            self.root.after(40, self._poll)
        except Exception:
            pass

    def _handle(self, event):
        kind = event.get("type")
        if kind == "user":
            self._ai_open = False
            self._append(f"\n{event.get('text', '')}\n", "user")
        elif kind == "delta":
            if not self._ai_open:
                self._ai_open = True
                self._append("\n", "ai")
                self._set_status("생성 중…")
            self._append(event.get("text", ""), "ai")
        elif kind == "done":
            self._ai_open = False
            self._append("\n", ())
            self._set_status("대기")
        elif kind == "pending":
            commands = event.get("commands") or []
            self._append(f"\n실행할 명령 {len(commands)}개 — 자동 실행이 꺼져 있습니다.\n", "note")
            for command in commands:
                self._add_run_row(command)
            self._set_status("대기")
        elif kind == "exec_start":
            self._append(f"\n$ {event.get('command', '')}\n", "cmd")
            self._set_status("명령 실행 중…")
        elif kind == "exec_done":
            self._render_result(event.get("result"))
            self._set_status("생성 중…")
        elif kind == "limit":
            self._append(
                f"\n연속 자동 실행 한도({self.session.max_runs}회)에 도달했습니다. 아래 버튼으로 직접 실행하세요.\n",
                "note",
            )
            for command in event.get("commands") or []:
                self._add_run_row(command)
            self._set_status("대기")
        elif kind == "note":
            self._append(f"\n{event.get('text', '')}\n", "note")
            self._set_status("대기")
        elif kind == "screenshot_start":
            self._append("\n📷 화면 캡처 중…\n", "note")
            self._set_status("화면 캡처 중…")
        elif kind == "screenshot_done":
            self._append(f"\n📷 화면을 모델에 전달했습니다 ({event.get('tool') or 'capture'})\n", "note")
            self._set_status("생성 중…")
        elif kind == "screenshot_failed":
            hint = event.get("hint") or ""
            text = f"\n📷 화면 캡처 실패: {event.get('text', '')}"
            if hint:
                text += "\n" + hint
            self._append(text + "\n", "err")
            self._set_status("생성 중…")
        elif kind == "screenshot_limit":
            self._append(
                f"\n📷 화면 캡처 한도(턴당 {self.session.max_screenshots}회)에 도달했습니다.\n",
                "note",
            )
            self._set_status("대기")
        elif kind == "error":
            self._ai_open = False
            self._append(f"\n⚠ {event.get('text', '')}\n", "err")
            self._set_status("오류", ERR_FG)
        elif kind == "cancelled":
            self._ai_open = False
            self._append("\n⏹ 중지됨\n", "note")
            self._set_status("대기")
        elif kind == "idle":
            self._ai_open = False
            self._set_busy(False)
        elif kind == "models":
            self._handle_models(event.get("names") or [], bool(event.get("auto_pick")))
        elif kind == "model_menu":
            if event.get("provider") not in (None, self.cfg.get("provider")):
                return
            self.model_cache = event.get("names") or []
            self._set_status("대기")
            self._show_model_menu(self.model_cache, event.get("x", 0), event.get("y", 0))

    def _render_result(self, result: CommandResult):
        if result is None:
            return
        status = f"[종료코드 {result.exit_code}" + (" · 시간초과" if result.timed_out else "") + f" · {result.duration:.2f}s]"
        self._append(status + "\n", "note")
        out = (result.stdout or "").rstrip()
        err = (result.stderr or "").rstrip()
        if out:
            self._append(truncate_output(out, MAX_OUTPUT_CHARS) + "\n", "out")
        if err:
            self._append(truncate_output(err, MAX_OUTPUT_CHARS) + "\n", "err")
        if not out and not err:
            self._append("(출력 없음)\n", "note")

    def _add_run_row(self, command: str):
        frame = tk.Frame(self.chat, bg=CMD_BG)
        preview = command if len(command) <= 70 else command[:69] + "…"
        tk.Label(
            frame, text="$ " + preview.replace("\n", " ; "), bg=CMD_BG, fg=CMD_FG,
            font=self.font_mono_sm, justify="left", anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(6, 4), pady=3)
        tk.Button(
            frame, text="▶ 실행", command=lambda c=command: self._run_manual(c),
            bg="#3a3f47", fg=FG, activebackground=ACCENT, activeforeground="white",
            relief="flat", bd=0, padx=6, cursor="hand2", highlightthickness=0,
            font=self.font_small,
        ).pack(side="right", padx=(0, 4), pady=2)
        self.chat.configure(state="normal")
        self.chat.window_create("end", window=frame, padx=8, pady=2)
        self.chat.insert("end", "\n")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    # --- 새 대화 / 설정 --------------------------------------------------
    def _on_new_chat(self):
        self.session.reset()
        self._ai_open = False
        try:
            self.chat.configure(state="normal")
            self.chat.delete("1.0", "end")
            self.chat.configure(state="disabled")
        except Exception:
            pass
        self.attachments = []
        self._render_chips()
        self._welcome()

    def _open_settings(self):
        try:
            SettingsDialog(self)
        except Exception as exc:
            self._append(f"\n설정 창을 열 수 없습니다: {exc}\n", "err")

    def apply_config(self):
        self.cfg = normalize_config(self.cfg)
        self.backend = make_backend(self.cfg)
        self.session.client = self.backend
        self.session.model = active_model(self.cfg)
        self.session.auto_exec = bool(self.cfg.get("auto_exec"))
        self.session.max_runs = max(1, int(self.cfg.get("max_auto_runs", 3)))
        self.session.history_limit = max(2, int(self.cfg.get("history_limit", 8)))
        self.session.options = build_options(int(self.cfg.get("num_ctx", 2048)), int(self.cfg.get("num_predict", 400)))
        self.session.max_text_chars = int(self.cfg.get("max_attach_chars", 2000))
        self.session.gui_control = bool(self.cfg.get("gui_control"))
        self.session.max_screenshots = max(0, int(self.cfg.get("max_screenshots", 2)))
        self.session.capture = self.capture
        self.session.screen_size = self.screen_size
        self._apply_topmost()
        self._refresh_gui_controls()
        self._update_model_labels()
        self.model_cache = []
        save_config(self.cfg)


class SettingsDialog:
    """⚙ 설정: 공급자(ollama/openai/anthropic)별 주소·키·모델, 실행 옵션."""

    def __init__(self, app: AIBarApp):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("AI Bar 설정")
        self.win.configure(bg=BG)
        try:
            self.win.attributes("-topmost", True)
        except Exception:
            pass
        width, height = 380, 560
        try:
            sw = app.root.winfo_screenwidth()
            x = max(0, sw - int(app.cfg.get("width", 380)) - width - 8)
        except Exception:
            x = 0
        try:
            self.win.geometry(f"{width}x{height}+{x}+40")
        except Exception:
            pass
        # 본 창이 제목표시줄 없는(overrideredirect) 모드여도 설정창을 누르면 바로 입력할 수 있게
        # 포커스를 강제로 준다. (창 안 어느 위젯을 눌러도 Toplevel 바인딩이 함께 울린다.)
        try:
            self.win.bind("<Button-1>", self._on_dialog_click, add="+")
        except Exception:
            pass

        cfg = app.cfg
        self.provider_var = tk.StringVar(value=cfg.get("provider") or "ollama")
        self.url_var = tk.StringVar(value=str(cfg.get("ollama_url") or DEFAULT_OLLAMA_URL))
        self.openai_url_var = tk.StringVar(value=str(cfg.get("openai_base_url") or DEFAULT_OPENAI_BASE))
        self.openai_key_var = tk.StringVar(value=str(cfg.get("openai_key") or ""))
        self.anthropic_url_var = tk.StringVar(value=str(cfg.get("anthropic_base_url") or DEFAULT_ANTHROPIC_BASE))
        self.anthropic_key_var = tk.StringVar(value=str(cfg.get("anthropic_key") or ""))
        self.model_var = tk.StringVar(value=active_model(cfg))
        self.auto_var = tk.BooleanVar(value=bool(cfg.get("auto_exec")))
        self.gui_var = tk.BooleanVar(value=bool(cfg.get("gui_control")))
        self.top_var = tk.BooleanVar(value=bool(cfg.get("always_on_top", True)))
        self.runs_var = tk.StringVar(value=str(cfg.get("max_auto_runs", 3)))
        self.ctx_var = tk.StringVar(value=str(cfg.get("num_ctx", 2048)))
        self.predict_var = tk.StringVar(value=str(cfg.get("num_predict", 400)))
        self.show_key_var = tk.BooleanVar(value=False)

        pad = {"padx": 12}
        tk.Label(self.win, text="공급자 (백엔드)", bg=BG, fg=MUTED, font=app.font_small).pack(anchor="w", pady=(10, 2), **pad)
        self.provider_combo = ttk.Combobox(self.win, textvariable=self.provider_var, values=list(PROVIDERS),
                                           state="readonly", font=app.font_small)
        self.provider_combo.pack(fill="x", **pad)
        try:
            self.provider_combo.bind("<<ComboboxSelected>>", self._on_provider_change)
        except Exception:
            pass
        self.provider_hint = tk.Label(self.win, text="", bg=BG, fg=MUTED, font=app.font_tiny, anchor="w")
        self.provider_hint.pack(fill="x", **pad)

        self.frames = {}
        self.combos = {}
        self._build_ollama_frame()
        self._build_openai_frame()
        self._build_anthropic_frame()

        self.show_key_check = tk.Checkbutton(
            self.win, text="키 표시", variable=self.show_key_var, command=self._toggle_key_show,
            bg=BG, fg=MUTED, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
            highlightthickness=0, font=app.font_tiny,
        )
        self.show_key_check.pack(anchor="w", **pad)

        self.status = tk.Label(self.win, text="", bg=BG, fg=MUTED, font=app.font_small, anchor="w", wraplength=340, justify="left")
        self.status.pack(fill="x", pady=(4, 4), **pad)

        tk.Checkbutton(self.win, text="자동 실행 (확인 없이 바로 셸 실행)", variable=self.auto_var,
                       bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
                       highlightthickness=0, font=app.font_small).pack(anchor="w", **pad)
        self.gui_check = tk.Checkbutton(
            self.win, text="🖥️ 화면 제어(GUI) — 스크린샷 · xdotool/wmctrl", variable=self.gui_var,
            bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
            highlightthickness=0, font=app.font_small,
        )
        self.gui_check.pack(anchor="w", **pad)
        tools = gui_tool_status()
        capture_text = ", ".join(tools["capture"]) or "없음"
        self.gui_hint = tk.Label(
            self.win,
            text=(f"캡처: {capture_text} · xdotool {'✔' if tools['xdotool'] else '✘'}"
                  f" · wmctrl {'✔' if tools['wmctrl'] else '✘'}\n"
                  "없으면: sudo apt install xdotool scrot wmctrl"),
            bg=BG, fg=MUTED, font=app.font_tiny, anchor="w", justify="left",
        )
        self.gui_hint.pack(fill="x", **pad)
        tk.Checkbutton(self.win, text="항상 위", variable=self.top_var, bg=BG, fg=FG,
                       selectcolor=PANEL, activebackground=BG, activeforeground=FG,
                       highlightthickness=0, font=app.font_small).pack(anchor="w", **pad)

        row3 = tk.Frame(self.win, bg=BG)
        row3.pack(fill="x", pady=(8, 2), **pad)
        for label, var, width in (("연속 실행", self.runs_var, 4), ("num_ctx", self.ctx_var, 6), ("num_predict", self.predict_var, 6)):
            tk.Label(row3, text=label, bg=BG, fg=MUTED, font=app.font_tiny).pack(side="left", padx=(0, 3))
            tk.Entry(row3, textvariable=var, width=width, bg=INPUT_BG, fg=FG,
                     insertbackground=FG, relief="flat", bd=3, font=app.font_small).pack(side="left", padx=(0, 10))

        row4 = tk.Frame(self.win, bg=BG)
        row4.pack(fill="x", pady=(10, 8), **pad)
        tk.Button(row4, text="저장", command=self.save, bg=ACCENT, fg="white", relief="flat",
                  bd=0, padx=16, cursor="hand2", highlightthickness=0,
                  activebackground="#2f6ae0", activeforeground="white",
                  font=app.font_small).pack(side="right")
        tk.Button(row4, text="취소", command=self.win.destroy, bg=PANEL, fg=FG, relief="flat",
                  bd=0, padx=12, cursor="hand2", highlightthickness=0,
                  activebackground="#3a3f47", activeforeground=FG,
                  font=app.font_small).pack(side="right", padx=(0, 6))

        self._on_provider_change(refresh=False)
        provider = self._current_provider()
        if provider == "ollama":
            self.refresh_models()
        elif provider == "openai" and self.openai_key_var.get().strip():
            self.refresh_models()
        elif provider == "anthropic" and self.anthropic_key_var.get().strip():
            self.refresh_models()
        self._on_dialog_click()  # 열자마자 키보드 입력을 받을 수 있게 포커스를 준다

    # --- 공급자별 입력 틀 -------------------------------------------------
    def _on_dialog_click(self, event=None):
        """설정창 클릭(또는 열기) 시 키보드 포커스를 강제로 준다."""
        try:
            self.win.focus_force()
        except Exception:
            pass
        return None

    def _build_ollama_frame(self):
        frame = tk.Frame(self.win, bg=BG)
        tk.Label(frame, text="Ollama 주소", bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w")
        row = tk.Frame(frame, bg=BG)
        row.pack(fill="x")
        tk.Entry(row, textvariable=self.url_var, bg=INPUT_BG, fg=FG, insertbackground=FG,
                 relief="flat", bd=4, font=self.app.font_small).pack(side="left", fill="x", expand=True)
        tk.Button(row, text="연결", command=self.refresh_models, bg=PANEL, fg=FG, relief="flat",
                  bd=0, padx=8, cursor="hand2", highlightthickness=0,
                  activebackground=ACCENT, activeforeground="white",
                  font=self.app.font_small).pack(side="left", padx=(4, 0))
        self._add_model_row(frame, "ollama")
        self.frames["ollama"] = frame

    def _build_openai_frame(self):
        frame = tk.Frame(self.win, bg=BG)
        tk.Label(frame, text="Base URL (OpenAI·Groq·OpenRouter·Gemini 호환)", bg=BG, fg=MUTED,
                 font=self.app.font_tiny).pack(anchor="w")
        tk.Entry(frame, textvariable=self.openai_url_var, bg=INPUT_BG, fg=FG, insertbackground=FG,
                 relief="flat", bd=4, font=self.app.font_small).pack(fill="x")
        tk.Label(frame, text="API Key", bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w", pady=(4, 0))
        self.openai_key_entry = tk.Entry(frame, textvariable=self.openai_key_var, show="•", bg=INPUT_BG, fg=FG,
                                         insertbackground=FG, relief="flat", bd=4, font=self.app.font_small)
        self.openai_key_entry.pack(fill="x")
        self._add_model_row(frame, "openai")
        self.frames["openai"] = frame

    def _build_anthropic_frame(self):
        frame = tk.Frame(self.win, bg=BG)
        tk.Label(frame, text="Base URL", bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w")
        tk.Entry(frame, textvariable=self.anthropic_url_var, bg=INPUT_BG, fg=FG, insertbackground=FG,
                 relief="flat", bd=4, font=self.app.font_small).pack(fill="x")
        tk.Label(frame, text="API Key", bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w", pady=(4, 0))
        self.anthropic_key_entry = tk.Entry(frame, textvariable=self.anthropic_key_var, show="•", bg=INPUT_BG, fg=FG,
                                            insertbackground=FG, relief="flat", bd=4, font=self.app.font_small)
        self.anthropic_key_entry.pack(fill="x")
        self._add_model_row(frame, "anthropic")
        self.frames["anthropic"] = frame

    def _add_model_row(self, parent, provider):
        tk.Label(parent, text="모델", bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w", pady=(6, 0))
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x")
        combo = ttk.Combobox(row, textvariable=self.model_var, values=self.app.model_cache,
                             state="readonly" if provider == "ollama" else "normal", font=self.app.font_small)
        combo.pack(side="left", fill="x", expand=True)
        tk.Button(row, text="🔄", command=self.refresh_models, bg=PANEL, fg=FG, relief="flat",
                  bd=0, padx=6, cursor="hand2", highlightthickness=0,
                  activebackground=ACCENT, activeforeground="white",
                  font=self.app.font_small).pack(side="left", padx=(4, 0))
        self.combos[provider] = combo
        if provider == "ollama":
            self.combo = combo  # 기존 이름 호환

    def _toggle_key_show(self):
        show = "" if self.show_key_var.get() else "•"
        for entry in (getattr(self, "openai_key_entry", None), getattr(self, "anthropic_key_entry", None)):
            try:
                if entry is not None:
                    entry.configure(show=show)
            except Exception:
                pass

    def _on_provider_change(self, event=None, refresh=True):
        provider = self.provider_var.get()
        if provider not in PROVIDERS:
            provider = "ollama"
            self.provider_var.set(provider)
        for frame in self.frames.values():
            try:
                frame.pack_forget()
            except Exception:
                pass
        frame = self.frames[provider]
        try:
            frame.pack(fill="x", pady=(6, 0), padx=12, after=self.provider_hint)
        except Exception:
            frame.pack(fill="x", pady=(6, 0), padx=12)
        try:
            self.provider_hint.configure(text=PROVIDER_LABELS.get(provider, provider))
        except Exception:
            pass
        cfg_models = self.app.cfg.get("models") or {}
        self.model_var.set(str(cfg_models.get(provider) or ""))
        if refresh:
            self.refresh_models()

    def _current_provider(self) -> str:
        provider = self.provider_var.get()
        return provider if provider in PROVIDERS else "ollama"

    def _backend_from_fields(self, provider: str):
        if provider == "openai":
            return OpenAIClient(self.openai_url_var.get(), self.openai_key_var.get(), timeout=10)
        if provider == "anthropic":
            return AnthropicClient(self.anthropic_url_var.get(), self.anthropic_key_var.get(), timeout=10)
        return OllamaClient(self.url_var.get() or DEFAULT_OLLAMA_URL, timeout=8)

    def _set_status(self, text: str, color: str = MUTED):
        try:
            self.status.configure(text=text, fg=color)
        except Exception:
            pass

    def refresh_models(self):
        provider = self._current_provider()
        self._set_status("모델 목록 불러오는 중…")
        try:
            self.win.update_idletasks()
        except Exception:
            pass
        try:
            names = self._backend_from_fields(provider).list_models()
        except BackendError as exc:
            self._set_status(str(exc), ERR_FG)
            try:
                self.combos[provider].configure(values=[])
            except Exception:
                pass
            return []
        self.app.model_cache = names
        try:
            self.combos[provider].configure(values=names)
        except Exception:
            pass
        if names and not self.model_var.get():
            self.model_var.set(names[0])
        if names:
            self._set_status(f"{len(names)}개 모델 발견", OK_FG)
        else:
            msg = "설치된 모델 없음 — ollama pull <모델>" if provider == "ollama" else "모델 목록 없음 — 모델명을 직접 입력하세요"
            self._set_status(msg, ERR_FG if provider == "ollama" else MUTED)
        return names

    def save(self):
        provider = self._current_provider()
        try:
            runs = max(1, int(str(self.runs_var.get()).strip()))
            ctx = max(512, int(str(self.ctx_var.get()).strip()))
            predict = max(64, int(str(self.predict_var.get()).strip()))
        except Exception:
            self._set_status("숫자 항목이 잘못되었습니다.", ERR_FG)
            return
        model = (self.model_var.get() or "").strip()
        if not model:
            self._set_status("모델명을 입력하거나 🔄 로 목록을 불러오세요.", ERR_FG)
            return
        if provider == "openai" and not (self.openai_key_var.get() or "").strip():
            self._set_status("OpenAI 호환 API 키를 입력하세요.", ERR_FG)
            return
        if provider == "anthropic" and not (self.anthropic_key_var.get() or "").strip():
            self._set_status("Anthropic API 키를 입력하세요.", ERR_FG)
            return

        cfg = self.app.cfg
        cfg.update({
            "provider": provider,
            "ollama_url": (self.url_var.get() or DEFAULT_OLLAMA_URL).strip(),
            "openai_base_url": (self.openai_url_var.get() or DEFAULT_OPENAI_BASE).strip(),
            "openai_key": (self.openai_key_var.get() or "").strip(),
            "anthropic_base_url": (self.anthropic_url_var.get() or DEFAULT_ANTHROPIC_BASE).strip(),
            "anthropic_key": (self.anthropic_key_var.get() or "").strip(),
            "auto_exec": bool(self.auto_var.get()),
            "gui_control": bool(self.gui_var.get()),
            "always_on_top": bool(self.top_var.get()),
            "max_auto_runs": runs,
            "num_ctx": ctx,
            "num_predict": predict,
        })
        set_active_model(cfg, model)
        self.app.apply_config()
        try:
            self.win.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="AI Bar — 리눅스용 초경량 AI 사이드바 (Ollama / OpenAI 호환 / Claude)")
    parser.add_argument("--provider", choices=list(PROVIDERS), default=None, help="백엔드 선택 (기본 ollama)")
    parser.add_argument("--ollama-url", default=None, help="Ollama 주소 (기본 http://localhost:11434)")
    parser.add_argument("--model", default=None, help="시작할 모델 이름")
    parser.add_argument("--width", type=int, default=None, help="사이드바 폭(px, 기본 380)")
    parser.add_argument("--version", action="version", version=f"ai-bar {APP_VERSION}")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    global tk, ttk, tkfont, filedialog
    args = parse_args(argv)
    try:
        import tkinter as _tk
        import tkinter.filedialog as _filedialog
        import tkinter.font as _tkfont
        import tkinter.ttk as _ttk
    except Exception as exc:
        sys.stderr.write(
            "tkinter를 불러올 수 없습니다: %s\n"
            "설치:  sudo apt install -y python3-tk\n" % (exc,)
        )
        return 2
    tk, ttk, tkfont, filedialog = _tk, _ttk, _tkfont, _filedialog

    cfg = load_config()
    if args.provider:
        cfg["provider"] = args.provider
    if args.ollama_url:
        cfg["ollama_url"] = args.ollama_url
    if args.model:
        cfg["provider"] = args.provider or cfg.get("provider") or "ollama"
        set_active_model(cfg, args.model)
    if args.width:
        cfg["width"] = args.width

    try:
        root = tk.Tk()
    except Exception as exc:
        sys.stderr.write(f"화면(DISPLAY)에 연결할 수 없습니다: {exc}\n")
        return 3
    root.title("AI Bar")
    AIBarApp(root, cfg)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
