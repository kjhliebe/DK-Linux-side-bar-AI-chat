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
  * 🧷 서랍(자동 숨김): 창 왼쪽 가장자리의 ▶ 를 누르면 화면 오른쪽 끝의 얇은 탭으로
    접히고, 탭의 ◀ 를 누르면 입력창 포커스를 되살려 다시 펼쳐진다.
  * 모델 로드 진행률: 첫 토큰이 오기 전 대기 시간을 0→95% 로 부드럽게 보여준다
    (Ollama /api/ps 로 이미 올라온 모델인지 확인, 실측 % 가 있으면 그것을 표시).
  * 다국어: 한국어 · English · 日本語 · 中文 (⚙ 설정 → 언어), 저장 즉시 반영
  * 답변 복사(1.2.3): 답변마다 아래에 단색 복사 아이콘 — 한 번 누르면 그 답변 전체가
    클립보드로. 본문은 드래그 선택 → Ctrl+C / 우클릭 복사도 그대로 된다.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import weakref
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "ai-bar"
APP_VERSION = "1.2.3"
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

# ---------------------------------------------------------------------------
# 다국어 (i18n) — 한국어 · English · 日本語 · 中文
# ---------------------------------------------------------------------------
LANGUAGES = ("ko", "en", "ja", "zh")
LANGUAGE_LABELS = {
    "ko": "한국어 (ko)",
    "en": "English (en)",
    "ja": "日本語 (ja)",
    "zh": "中文 (zh)",
}
DEFAULT_LANGUAGE = "ko"

# UI 문자열 사전. 키 하나에 네 언어가 나란히 들어 있어 빠진 번역을 찾기 쉽다.
# 값은 str.format() 으로 채운다. 중괄호를 글자로 쓰려면 {{ }} 로 적을 것.
TEXT = {
    # --- 창 / 상단 바 / 하단 바 ---
    "app.title": {"ko": "AI Bar", "en": "AI Bar", "ja": "AI Bar", "zh": "AI Bar"},
    "top.always_on_top": {"ko": "항상 위", "en": "Always on top", "ja": "常に手前", "zh": "始终置顶"},
    "top.gui_toggle": {"ko": "🖥️ 화면 제어", "en": "🖥️ Screen control", "ja": "🖥️ 画面制御", "zh": "🖥️ 屏幕控制"},
    "model.none_short": {"ko": "모델 없음", "en": "no model", "ja": "モデルなし", "zh": "无模型"},
    "model.none_hint": {
        "ko": "모델 없음 — ⚙ 설정", "en": "No model — ⚙ settings",
        "ja": "モデル未選択 — ⚙ 設定", "zh": "未选择模型 — ⚙ 设置",
    },
    "status.idle": {"ko": "대기", "en": "Ready", "ja": "待機", "zh": "待机"},
    "status.generating": {"ko": "생성 중…", "en": "Generating…", "ja": "生成中…", "zh": "生成中…"},
    "status.executing": {"ko": "명령 실행 중…", "en": "Running command…", "ja": "コマンド実行中…", "zh": "正在执行命令…"},
    "status.capturing": {"ko": "화면 캡처 중…", "en": "Capturing screen…", "ja": "画面キャプチャ中…", "zh": "正在截屏…"},
    "status.capture_pending": {"ko": "📷 화면 캡처 중…", "en": "📷 Capturing screen…", "ja": "📷 画面キャプチャ中…", "zh": "📷 正在截屏…"},
    "status.captured": {"ko": "📷 첨부됨", "en": "📷 Attached", "ja": "📷 添付済み", "zh": "📷 已附加"},
    "status.error": {"ko": "오류", "en": "Error", "ja": "エラー", "zh": "错误"},
    "status.loading_models": {"ko": "모델 목록 불러오는 중…", "en": "Loading model list…", "ja": "モデル一覧を読み込み中…", "zh": "正在加载模型列表…"},
    "button.send": {"ko": "전송 ⏎", "en": "Send ⏎", "ja": "送信 ⏎", "zh": "发送 ⏎"},
    "button.stop": {"ko": "■ 중지", "en": "■ Stop", "ja": "■ 停止", "zh": "■ 停止"},
    "button.run": {"ko": "▶ 실행", "en": "▶ Run", "ja": "▶ 実行", "zh": "▶ 运行"},
    "button.save": {"ko": "저장", "en": "Save", "ja": "保存", "zh": "保存"},
    "button.cancel": {"ko": "취소", "en": "Cancel", "ja": "キャンセル", "zh": "取消"},
    "button.connect": {"ko": "연결", "en": "Connect", "ja": "接続", "zh": "连接"},
    "version.short": {"ko": "v{version}", "en": "v{version}", "ja": "v{version}", "zh": "v{version}"},

    # --- 시작 안내 ---
    "welcome.title": {"ko": "\n🤖 AI Bar\n", "en": "\n🤖 AI Bar\n", "ja": "\n🤖 AI Bar\n", "zh": "\n🤖 AI Bar\n"},
    "welcome.body": {
        "ko": ("오른쪽 바 채팅으로 리눅스를 조작합니다. ⚙ 설정에서 백엔드(Ollama/OpenAI 호환/Claude)와 모델을 고르세요.\n"
               "Enter 전송 · Shift+Enter 줄바꿈 · 📎 사진/파일 첨부 · 📷 현재 화면 캡처 첨부 · 맨 아래 ▾ 로 모델 즉시 변경\n"
               "🖥️ 화면 제어를 켜면 AI가 [SCREENSHOT]으로 화면을 보고 xdotool/wmctrl 로 클릭·입력할 수 있습니다.\n"
               "🧷 창 왼쪽 가장자리의 ▶ 를 누르면 서랍으로 접히고, 화면 오른쪽 끝 ◀ 로 다시 엽니다.\n"
               "예) \"디스크 용량 확인해줘\"  \"10MB 넘는 파일 찾아줘\"  \"이 폴더 최근 커밋 보여줘\"\n"),
        "en": ("Chat in the right sidebar to drive Linux. Pick a backend (Ollama / OpenAI-compatible / Claude) and a model in ⚙ settings.\n"
               "Enter to send · Shift+Enter for a new line · 📎 attach a photo or file · 📷 attach the current screen · ▾ at the bottom switches models instantly\n"
               "Turn on 🖥️ screen control and the AI can look at your screen with [SCREENSHOT] and click or type with xdotool/wmctrl.\n"
               "Press ▶ at the left edge to hide the bar in the drawer tab; press ◀ at the right edge to bring it back.\n"
               "Try: \"check disk usage\"  \"find files over 10MB\"  \"show the last commits in this folder\"\n"),
        "ja": ("右側のバーでチャットしながら Linux を操作します。⚙ 設定でバックエンド(Ollama / OpenAI 互換 / Claude)とモデルを選んでください。\n"
               "Enter 送信 · Shift+Enter 改行 · 📎 写真・ファイル添付 · 📷 現在の画面を添付 · 一番下の ▾ でモデル即時変更\n"
               "🖥️ 画面制御を ON にすると、AI が [SCREENSHOT] で画面を見て xdotool/wmctrl でクリック・入力できます。\n"
               "左端の ▶ を押すとドロワーに格納され、画面右端の ◀ で元に戻ります。\n"
               "例) 「ディスク容量を確認して」「10MB 超のファイルを探して」「このフォルダの最近のコミットを見せて」\n"),
        "zh": ("在右侧栏聊天即可操作 Linux。请在 ⚙ 设置中选择后端(Ollama / OpenAI 兼容 / Claude)和模型。\n"
               "Enter 发送 · Shift+Enter 换行 · 📎 附加图片或文件 · 📷 附加当前屏幕 · 底部 ▾ 可立即切换模型\n"
               "开启 🖥️ 屏幕控制后，AI 可以用 [SCREENSHOT] 查看屏幕，并用 xdotool/wmctrl 点击和输入。\n"
               "点击窗口左边缘的 ▶ 会收起到抽屉标签；点击屏幕右边缘的 ◀ 再展开。\n"
               "例如：“查看磁盘用量”“找出超过 10MB 的文件”“显示此文件夹最近的提交”\n"),
    },

    # --- 채팅 안내(이벤트) ---
    "note.pending": {
        "ko": "실행할 명령 {count}개 — 자동 실행이 꺼져 있습니다.",
        "en": "{count} command(s) to run — auto-run is off.",
        "ja": "実行するコマンド {count}件 — 自動実行は OFF です。",
        "zh": "有 {count} 条命令待运行 — 自动执行已关闭。",
    },
    "note.limit": {
        "ko": "연속 자동 실행 한도({count}회)에 도달했습니다. 아래 버튼으로 직접 실행하세요.",
        "en": "Reached the auto-run limit ({count} per request). Use the buttons below to run the rest.",
        "ja": "連続自動実行の上限({count}回)に達しました。下のボタンで実行してください。",
        "zh": "已达到连续自动执行上限({count} 次)。请用下方按钮手动执行。",
    },
    "note.capture_start": {"ko": "📷 화면 캡처 중…", "en": "📷 Capturing the screen…", "ja": "📷 画面をキャプチャ中…", "zh": "📷 正在截屏…"},
    "note.capture_done": {
        "ko": "📷 화면을 모델에 전달했습니다 ({tool})", "en": "📷 Screen sent to the model ({tool})",
        "ja": "📷 画面をモデルに渡しました ({tool})", "zh": "📷 已将屏幕发送给模型 ({tool})",
    },
    "note.capture_failed": {
        "ko": "📷 화면 캡처 실패: {error}", "en": "📷 Screen capture failed: {error}",
        "ja": "📷 画面キャプチャ失敗: {error}", "zh": "📷 截屏失败：{error}",
    },
    "note.capture_limit": {
        "ko": "📷 화면 캡처 한도(턴당 {count}회)에 도달했습니다.",
        "en": "📷 Reached the capture limit ({count} per turn).",
        "ja": "📷 画面キャプチャの上限(1ターン {count}回)に達しました。",
        "zh": "📷 已达到截屏上限(每轮 {count} 次)。",
    },
    "note.error": {"ko": "⚠ {text}", "en": "⚠ {text}", "ja": "⚠ {text}", "zh": "⚠ {text}"},
    "note.cancelled": {"ko": "⏹ 중지됨", "en": "⏹ Stopped", "ja": "⏹ 停止しました", "zh": "⏹ 已停止"},
    "note.cancel_request": {"ko": "⏹ 중지 요청…", "en": "⏹ Stopping…", "ja": "⏹ 停止を要求中…", "zh": "⏹ 正在停止…"},
    "note.no_output": {"ko": "(출력 없음)", "en": "(no output)", "ja": "(出力なし)", "zh": "(无输出)"},
    "note.exit_code": {
        "ko": "[종료코드 {code}{timed_out} · {duration:.2f}s]",
        "en": "[exit code {code}{timed_out} · {duration:.2f}s]",
        "ja": "[終了コード {code}{timed_out} · {duration:.2f}s]",
        "zh": "[退出码 {code}{timed_out} · {duration:.2f}s]",
    },
    "note.timed_out_tag": {"ko": " · 시간초과", "en": " · timeout", "ja": " · タイムアウト", "zh": " · 超时"},
    "note.attach_max": {
        "ko": "첨부는 최대 {count}개까지 가능합니다.", "en": "You can attach up to {count} files.",
        "ja": "添付は最大 {count}個までです。", "zh": "最多只能附加 {count} 个文件。",
    },
    "note.attach_duplicate": {"ko": "이미 첨부된 파일입니다.", "en": "That file is already attached.", "ja": "すでに添付されています。", "zh": "该文件已附加。"},
    "note.screen_duplicate": {"ko": "이미 첨부된 화면입니다.", "en": "That screen is already attached.", "ja": "すでに添付された画面です。", "zh": "该屏幕已附加。"},
    "note.screen_attached": {
        "ko": "📷 현재 화면을 첨부했습니다 ({tool}, {size})", "en": "📷 Attached the current screen ({tool}, {size})",
        "ja": "📷 現在の画面を添付しました ({tool}, {size})", "zh": "📷 已附加当前屏幕 ({tool}, {size})",
    },
    "note.file_dialog_failed": {
        "ko": "파일 선택 창을 열 수 없습니다: {error}", "en": "Could not open the file picker: {error}",
        "ja": "ファイル選択画面を開けません: {error}", "zh": "无法打开文件选择窗口：{error}",
    },
    "note.attach_failed": {"ko": "첨부 실패: {error}", "en": "Attach failed: {error}", "ja": "添付失敗: {error}", "zh": "附加失败：{error}"},
    "note.need_model": {
        "ko": "⚙ 설정에서 사용할 모델을 먼저 선택하세요.", "en": "Choose a model in ⚙ settings first.",
        "ja": "⚙ 設定で使用するモデルを選んでください。", "zh": "请先在 ⚙ 设置中选择模型。",
    },
    "note.busy": {
        "ko": "지금은 다른 작업 중입니다. 끝난 뒤 실행하세요.", "en": "Another task is running. Try again when it finishes.",
        "ja": "今は別の処理中です。終わってから実行してください。", "zh": "当前有其他任务。请结束后再试。",
    },
    "note.render_error": {"ko": "(표시 오류: {error})", "en": "(render error: {error})", "ja": "(表示エラー: {error})", "zh": "(显示错误：{error})"},
    "note.settings_failed": {
        "ko": "설정 창을 열 수 없습니다: {error}", "en": "Could not open settings: {error}",
        "ja": "設定画面を開けません: {error}", "zh": "无法打开设置：{error}",
    },
    "note.models_loading": {"ko": "모델 목록을 불러오는 중…", "en": "Loading model list…", "ja": "モデル一覧を読み込み中…", "zh": "正在加载模型列表…"},
    "note.sudo_prompt": {
        "ko": "🔑 sudo 암호가 필요해 입력 창을 띄웠습니다. 암호는 이 컴퓨터 안에서만, 파일로 남기지 않고 씁니다.",
        "en": "🔑 sudo needs your password — a small input window is open. The password stays on this computer and is never written to a file.",
        "ja": "🔑 sudo のパスワードが必要なので入力画面を開きました。パスワードはこの PC 内だけで使い、ファイルには残しません。",
        "zh": "🔑 sudo 需要密码，已打开输入窗口。密码只在本机使用，不会写入文件。",
    },
    "note.sudo_cancelled": {
        "ko": "🔑 sudo 암호를 입력하지 않았습니다. 관리자 권한이 필요한 명령은 실패할 수 있습니다.",
        "en": "🔑 No sudo password entered. Commands that need root will fail.",
        "ja": "🔑 sudo のパスワードが入力されませんでした。管理者権限が必要なコマンドは失敗します。",
        "zh": "🔑 未输入 sudo 密码。需要管理员权限的命令会失败。",
    },
    "note.sudo_window_failed": {
        "ko": "sudo 암호 창을 열 수 없습니다: {error}", "en": "Could not open the sudo password window: {error}",
        "ja": "sudo パスワード画面を開けません: {error}", "zh": "无法打开 sudo 密码窗口：{error}",
    },
    "sudo.title": {"ko": "관리자(sudo) 암호", "en": "Administrator (sudo) password", "ja": "管理者(sudo)パスワード", "zh": "管理员 (sudo) 密码"},
    "sudo.prompt": {
        "ko": "이 명령에 관리자 암호가 필요합니다:\n{command}",
        "en": "This command needs your administrator password:\n{command}",
        "ja": "このコマンドには管理者パスワードが必要です:\n{command}",
        "zh": "此命令需要管理员密码：\n{command}",
    },
    "sudo.hint": {
        "ko": "암호는 이 창에서만 쓰고 파일로 저장하지 않습니다 (sudo 가 잠시 기억합니다).",
        "en": "Used only in this window and never written to a file (sudo remembers it for a few minutes).",
        "ja": "パスワードはこの画面だけで使い、ファイルには保存しません(sudo がしばらく記憶します)。",
        "zh": "密码仅在此窗口使用，不会写入文件 (sudo 会短时记住)。",
    },
    "sudo.ok": {"ko": "확인", "en": "OK", "ja": "OK", "zh": "确定"},
    "sudo.cancel": {"ko": "취소", "en": "Cancel", "ja": "キャンセル", "zh": "取消"},
    "note.no_ollama_models": {
        "ko": "설치된 Ollama 모델이 없습니다. (인터넷 테더링 후 `ollama pull qwen2.5-coder:1.5b`)",
        "en": "No Ollama models installed. (With internet: `ollama pull qwen2.5-coder:1.5b`)",
        "ja": "インストール済みの Ollama モデルがありません。(ネット接続時に `ollama pull qwen2.5-coder:1.5b`)",
        "zh": "没有已安装的 Ollama 模型。(联网后执行 `ollama pull qwen2.5-coder:1.5b`)",
    },
    "note.no_models_provider": {
        "ko": "{provider} 모델 목록을 받지 못했습니다. ⚙ 설정에서 모델명을 직접 입력하세요.",
        "en": "Could not fetch the {provider} model list. Type the model name in ⚙ settings.",
        "ja": "{provider} のモデル一覧を取得できませんでした。⚙ 設定でモデル名を直接入力してください。",
        "zh": "无法获取 {provider} 模型列表。请在 ⚙ 设置中直接输入模型名。",
    },
    "note.model_auto": {"ko": "모델 자동 선택: {model}", "en": "Auto-selected model: {model}", "ja": "モデル自動選択: {model}", "zh": "自动选择模型：{model}"},
    "note.model_changed": {"ko": "모델 변경 → {provider} / {model}", "en": "Model changed → {provider} / {model}", "ja": "モデル変更 → {provider} / {model}", "zh": "模型已切换 → {provider} / {model}"},
    "note.provider_changed": {"ko": "공급자 변경 → {provider}", "en": "Backend changed → {provider}", "ja": "バックエンド変更 → {provider}", "zh": "后端已切换 → {provider}"},
    "note.gui_on": {
        "ko": "🖥️ 화면 제어 ON — 프롬프트에 [SCREENSHOT]·xdotool/wmctrl 안내 3줄을 더했습니다.",
        "en": "🖥️ Screen control ON — 3 short lines about [SCREENSHOT] and xdotool/wmctrl were added to the prompt.",
        "ja": "🖥️ 画面制御 ON — プロンプトに [SCREENSHOT]・xdotool/wmctrl の案内3行を追加しました。",
        "zh": "🖥️ 屏幕控制已开启 — 提示词中增加了关于 [SCREENSHOT] 与 xdotool/wmctrl 的三行说明。",
    },
    "note.gui_off": {
        "ko": "🖥️ 화면 제어 OFF — 초경량 프롬프트(≈130토큰)로 돌아갑니다.",
        "en": "🖥️ Screen control OFF — back to the ultra-light prompt (≈130 tokens).",
        "ja": "🖥️ 画面制御 OFF — 超軽量プロンプト(約130トークン)に戻ります。",
        "zh": "🖥️ 屏幕控制已关闭 — 恢复超轻量提示词(约130 token)。",
    },
    "note.gui_capture_tools": {"ko": "· 캡처 도구: {tools}", "en": "· Capture tools: {tools}", "ja": "· キャプチャツール: {tools}", "zh": "· 截图工具：{tools}"},
    "note.gui_capture_missing": {"ko": "· 캡처 도구 없음: {hint}", "en": "· No capture tool: {hint}", "ja": "· キャプチャツールなし: {hint}", "zh": "· 没有截图工具：{hint}"},
    "note.gui_tools_missing": {"ko": "· 제어 도구 없음({tools}): {hint}", "en": "· Missing control tools ({tools}): {hint}", "ja": "· 制御ツールなし({tools}): {hint}", "zh": "· 缺少控制工具({tools})：{hint}"},
    "note.gui_text_model": {
        "ko": "· 현재 모델({model})은 화면을 볼 수 없습니다. llava·gemma3·qwen2.5vl 같은 비전 모델로 바꾸세요.",
        "en": "· The current model ({model}) cannot see images. Switch to a vision model such as llava, gemma3 or qwen2.5vl.",
        "ja": "· 現在のモデル({model})は画像を見られません。llava・gemma3・qwen2.5vl などのビジョンモデルに変えてください。",
        "zh": "· 当前模型({model})无法查看图像。请换用 llava、gemma3、qwen2.5vl 等视觉模型。",
    },
    "note.screenshot_ignored": {
        "ko": "화면 제어가 꺼져 있어 [SCREENSHOT] 을 무시했습니다. 상단 🖥️ 를 켜면 AI가 화면을 볼 수 있습니다.",
        "en": "[SCREENSHOT] was ignored because screen control is off. Turn on 🖥️ at the top to let the AI see the screen.",
        "ja": "画面制御が OFF のため [SCREENSHOT] を無視しました。上部の 🖥️ を ON にすると AI が画面を見られます。",
        "zh": "屏幕控制已关闭，已忽略 [SCREENSHOT]。开启顶部的 🖥️ 后 AI 即可查看屏幕。",
    },
    "note.screenshot_not_ready": {
        "ko": "화면 캡처가 준비되지 않았습니다.", "en": "Screen capture is not ready.",
        "ja": "画面キャプチャの準備ができていません。", "zh": "截屏尚未就绪。",
    },
    "note.screenshot_limit": {
        "ko": "화면 캡처 한도에 도달했습니다.", "en": "Reached the screen capture limit.",
        "ja": "画面キャプチャの上限に達しました。", "zh": "已达到截屏上限。",
    },
    "note.screenshot_hint_follow": {
        "ko": "화면 없이 확인할 수 있는 방법을 쓰거나 사용자에게 물어라.",
        "en": "Use another way to check, or ask the user.",
        "ja": "画面なしで確認できる方法を使うか、ユーザーに聞いてください。",
        "zh": "请用不依赖屏幕的办法确认，或询问用户。",
    },
    "note.language_changed": {"ko": "🌐 언어: {language}", "en": "🌐 Language: {language}", "ja": "🌐 言語: {language}", "zh": "🌐 语言：{language}"},
    "note.drawer_collapsed": {
        "ko": "➡ 서랍으로 접었습니다. 화면 오른쪽 끝의 ◀ 를 누르면 다시 열립니다.",
        "en": "➡ Hidden into the drawer. Click ◀ at the right edge of the screen to open it again.",
        "ja": "➡ ドロワーに格納しました。画面右端の ◀ を押すと再び開きます。",
        "zh": "➡ 已收起到抽屉。点击屏幕右边缘的 ◀ 可再次展开。",
    },
    "note.drawer_expanded": {"ko": "⬅ 서랍에서 다시 열었습니다.", "en": "⬅ Opened from the drawer.", "ja": "⬅ ドロワーから開きました。", "zh": "⬅ 已从抽屉展开。"},
    "note.drawer_disabled": {
        "ko": "서랍(자동 숨김)이 꺼져 있습니다. ⚙ 설정에서 켤 수 있습니다.",
        "en": "The drawer (auto-hide) is off. You can turn it on in ⚙ settings.",
        "ja": "ドロワー(自動格納)は OFF です。⚙ 設定で ON にできます。",
        "zh": "抽屉(自动隐藏)已关闭。可在 ⚙ 设置中开启。",
    },
    "tip.collapse_drawer": {"ko": "서랍으로 접기", "en": "Hide into the drawer", "ja": "ドロワーに格納", "zh": "收起到抽屉"},
    "tip.expand_drawer": {"ko": "서랍에서 열기", "en": "Open from the drawer", "ja": "ドロワーから開く", "zh": "从抽屉展开"},
    "tip.close": {"ko": "닫기", "en": "Close", "ja": "閉じる", "zh": "关闭"},
    "tip.new_chat": {"ko": "새 대화 (기록 지우기)", "en": "New chat (clear history)", "ja": "新しい会話 (履歴を消す)", "zh": "新对话 (清空记录)"},
    "tip.settings": {"ko": "설정 열기", "en": "Open settings", "ja": "設定を開く", "zh": "打开设置"},
    "tip.gui": {
        "ko": "화면 제어 — 스크린샷 · 클릭·입력", "en": "Screen control — screenshot, click and type",
        "ja": "画面制御 — スクショ・クリック・入力", "zh": "屏幕控制 — 截图、点击、输入",
    },
    "tip.attach": {
        "ko": "사진·파일 첨부", "en": "Attach a photo or file",
        "ja": "写真・ファイルを添付", "zh": "附加图片或文件",
    },
    "tip.screenshot": {
        "ko": "현재 화면을 찍어 첨부", "en": "Capture the current screen",
        "ja": "現在の画面をキャプチャ", "zh": "截取当前屏幕",
    },
    "tip.model_menu": {
        "ko": "모델·백엔드 바꾸기", "en": "Switch model or backend",
        "ja": "モデル・バックエンドを変更", "zh": "切换模型或后端",
    },

    # --- 모델 로드 진행률 ---
    "progress.load": {
        "ko": "모델 불러오는 중… {percent}% ({seconds}s)", "en": "Loading model… {percent}% ({seconds}s)",
        "ja": "モデルを読み込み中… {percent}% ({seconds}s)", "zh": "正在加载模型… {percent}% ({seconds}s)",
    },
    "progress.ready": {
        "ko": "응답 준비 중… {percent}% ({seconds}s)", "en": "Preparing the reply… {percent}% ({seconds}s)",
        "ja": "応答を準備中… {percent}% ({seconds}s)", "zh": "正在准备回复… {percent}% ({seconds}s)",
    },
    "progress.wait": {
        "ko": "응답 대기 중… {percent}% ({seconds}s)", "en": "Waiting for a reply… {percent}% ({seconds}s)",
        "ja": "応答を待機中… {percent}% ({seconds}s)", "zh": "正在等待回复… {percent}% ({seconds}s)",
    },
    "progress.pull": {
        "ko": "모델 내려받는 중… {percent}% ({seconds}s)", "en": "Downloading model… {percent}% ({seconds}s)",
        "ja": "モデルをダウンロード中… {percent}% ({seconds}s)", "zh": "正在下载模型… {percent}% ({seconds}s)",
    },
    "progress.done": {"ko": "100% · 응답 시작", "en": "100% · streaming", "ja": "100% · 応答開始", "zh": "100% · 开始回复"},

    # --- 메뉴 ---
    "menu.copy_selection": {"ko": "선택 복사", "en": "Copy selection", "ja": "選択範囲をコピー", "zh": "复制选中内容"},
    "menu.copy_all": {"ko": "전체 복사", "en": "Copy all", "ja": "すべてコピー", "zh": "全部复制"},
    "menu.new_chat": {"ko": "새 대화", "en": "New chat", "ja": "新しい会話", "zh": "新对话"},
    "tip.copy_answer": {
        "ko": "이 답변 전체 복사", "en": "Copy this whole answer",
        "ja": "この回答をすべてコピー", "zh": "复制这段回答",
    },
    "note.copied": {"ko": "복사됨", "en": "Copied", "ja": "コピーしました", "zh": "已复制"},
    "menu.settings": {"ko": "⚙ 설정 열기…", "en": "⚙ Open settings…", "ja": "⚙ 設定を開く…", "zh": "⚙ 打开设置…"},
    "menu.no_models": {
        "ko": "({provider} 모델 목록 없음)", "en": "(no {provider} models)",
        "ja": "({provider} のモデル一覧なし)", "zh": "(没有 {provider} 模型)",
    },

    # --- 설정 창 ---
    "settings.title": {"ko": "AI Bar 설정", "en": "AI Bar settings", "ja": "AI Bar 設定", "zh": "AI Bar 设置"},
    "settings.language": {"ko": "언어 (Language)", "en": "Language", "ja": "言語 (Language)", "zh": "语言 (Language)"},
    "settings.provider": {"ko": "공급자 (백엔드)", "en": "Backend provider", "ja": "プロバイダー (バックエンド)", "zh": "服务提供方 (后端)"},
    "settings.ollama_url": {"ko": "Ollama 주소", "en": "Ollama URL", "ja": "Ollama アドレス", "zh": "Ollama 地址"},
    "settings.base_url_openai": {
        "ko": "Base URL (OpenAI·Groq·OpenRouter·Gemini 호환)",
        "en": "Base URL (OpenAI / Groq / OpenRouter / Gemini compatible)",
        "ja": "Base URL (OpenAI・Groq・OpenRouter・Gemini 互換)",
        "zh": "Base URL (兼容 OpenAI / Groq / OpenRouter / Gemini)",
    },
    "settings.base_url": {"ko": "Base URL", "en": "Base URL", "ja": "Base URL", "zh": "Base URL"},
    "settings.api_key": {"ko": "API Key", "en": "API Key", "ja": "API Key", "zh": "API Key"},
    "settings.model": {"ko": "모델", "en": "Model", "ja": "モデル", "zh": "模型"},
    "settings.show_key": {"ko": "키 표시", "en": "Show key", "ja": "キーを表示", "zh": "显示密钥"},
    "settings.auto_exec": {
        "ko": "자동 실행 (확인 없이 바로 셸 실행)", "en": "Auto-run (execute shell commands without asking)",
        "ja": "自動実行 (確認なしでシェル実行)", "zh": "自动执行 (无需确认直接运行 Shell)",
    },
    "settings.gui": {
        "ko": "🖥️ 화면 제어(GUI) — 스크린샷 · xdotool/wmctrl", "en": "🖥️ Screen control (GUI) — screenshots · xdotool/wmctrl",
        "ja": "🖥️ 画面制御(GUI) — スクリーンショット · xdotool/wmctrl", "zh": "🖥️ 屏幕控制(GUI) — 截图 · xdotool/wmctrl",
    },
    "settings.drawer": {
        "ko": "🧷 서랍 (오른쪽 끝으로 숨기기)", "en": "🧷 Drawer (hide to the right edge)",
        "ja": "🧷 ドロワー (右端に格納)", "zh": "🧷 抽屉 (收起到右边缘)",
    },
    "settings.drawer_hint": {
        "ko": "켜면 창 왼쪽 가장자리의 ▶ 로 오른쪽 끝 얇은 탭에 접습니다. 탭의 ◀ 로 다시 엽니다.",
        "en": "When on, ▶ at the left edge hides the bar into a thin tab at the right edge; ◀ on the tab opens it again.",
        "ja": "ON にすると左端の ▶ で右端の細いタブに格納され、タブの ◀ で元に戻ります。",
        "zh": "开启后，点击左边缘的 ▶ 可收起到右边缘的细标签；点击标签上的 ◀ 再展开。",
    },
    "settings.always_on_top": {"ko": "항상 위", "en": "Always on top", "ja": "常に手前", "zh": "始终置顶"},
    "settings.max_runs": {"ko": "연속 실행", "en": "Auto-runs", "ja": "連続実行", "zh": "连续执行"},
    "settings.gui_hint": {
        "ko": "캡처: {tools} · xdotool {xdotool} · wmctrl {wmctrl}\n없으면: sudo apt install xdotool scrot wmctrl (deb 설치 시 자동)",
        "en": "Capture: {tools} · xdotool {xdotool} · wmctrl {wmctrl}\nIf missing: sudo apt install xdotool scrot wmctrl (automatic with the deb)",
        "ja": "キャプチャ: {tools} · xdotool {xdotool} · wmctrl {wmctrl}\n無い場合: sudo apt install xdotool scrot wmctrl (deb で自動)",
        "zh": "截图：{tools} · xdotool {xdotool} · wmctrl {wmctrl}\n若缺少：sudo apt install xdotool scrot wmctrl (安装 deb 时自动)",
    },
    "settings.none": {"ko": "없음", "en": "none", "ja": "なし", "zh": "无"},
    "settings.models_found": {
        "ko": "{count}개 모델 발견", "en": "{count} model(s) found", "ja": "{count}個のモデルを検出", "zh": "发现 {count} 个模型",
    },
    "settings.no_local_models": {
        "ko": "설치된 모델 없음 — ollama pull <모델>", "en": "No models installed — ollama pull <model>",
        "ja": "モデルなし — ollama pull <モデル>", "zh": "没有已安装模型 — ollama pull <模型>",
    },
    "settings.no_models_manual": {
        "ko": "모델 목록 없음 — 모델명을 직접 입력하세요", "en": "No model list — type the model name",
        "ja": "モデル一覧なし — モデル名を直接入力してください", "zh": "无模型列表 — 请直接输入模型名",
    },
    "settings.bad_number": {"ko": "숫자 항목이 잘못되었습니다.", "en": "Some numeric fields are invalid.", "ja": "数値項目が正しくありません。", "zh": "数字项无效。"},
    "settings.enter_model": {
        "ko": "모델명을 입력하거나 🔄 로 목록을 불러오세요.", "en": "Type a model name or press 🔄 to load the list.",
        "ja": "モデル名を入力するか 🔄 で一覧を読み込んでください。", "zh": "请输入模型名，或按 🔄 加载列表。",
    },
    "settings.need_openai_key": {"ko": "OpenAI 호환 API 키를 입력하세요.", "en": "Enter an OpenAI-compatible API key.", "ja": "OpenAI 互換 API キーを入力してください。", "zh": "请输入 OpenAI 兼容 API 密钥。"},
    "settings.need_anthropic_key": {"ko": "Anthropic API 키를 입력하세요.", "en": "Enter the Anthropic API key.", "ja": "Anthropic API キーを入力してください。", "zh": "请输入 Anthropic API 密钥。"},

    # --- 첨부 파일 선택 ---
    "attach.title": {"ko": "사진 또는 파일 첨부", "en": "Attach a photo or file", "ja": "写真・ファイルを添付", "zh": "附加图片或文件"},
    "attach.images": {"ko": "이미지", "en": "Images", "ja": "画像", "zh": "图片"},
    "attach.texts": {"ko": "텍스트/코드", "en": "Text/code", "ja": "テキスト/コード", "zh": "文本/代码"},
    "attach.all": {"ko": "모든 파일", "en": "All files", "ja": "すべてのファイル", "zh": "所有文件"},

    # --- 공급자 이름 ---
    "provider.ollama": {"ko": "Ollama (로컬)", "en": "Ollama (local)", "ja": "Ollama (ローカル)", "zh": "Ollama (本地)"},
    "provider.openai": {
        "ko": "OpenAI 호환 (GPT·Groq·OpenRouter·Gemini)", "en": "OpenAI-compatible (GPT · Groq · OpenRouter · Gemini)",
        "ja": "OpenAI 互換 (GPT・Groq・OpenRouter・Gemini)", "zh": "OpenAI 兼容 (GPT · Groq · OpenRouter · Gemini)",
    },
    "provider.anthropic": {"ko": "Anthropic Claude", "en": "Anthropic Claude", "ja": "Anthropic Claude", "zh": "Anthropic Claude"},

    # --- 오류/경고 ---
    "error.no_model": {
        "ko": "모델이 선택되지 않았습니다. ⚙ 설정에서 모델을 고르세요.", "en": "No model selected. Choose one in ⚙ settings.",
        "ja": "モデルが選択されていません。⚙ 設定で選んでください。", "zh": "未选择模型。请在 ⚙ 设置中选择。",
    },
    "error.ollama_connect": {
        "ko": "Ollama에 연결할 수 없습니다 ({url}). 터미널에서 `ollama serve` 가 떠 있는지 확인하세요.",
        "en": "Cannot reach Ollama ({url}). Check that `ollama serve` is running.",
        "ja": "Ollama に接続できません ({url})。`ollama serve` が動いているか確認してください。",
        "zh": "无法连接 Ollama ({url})。请确认 `ollama serve` 是否在运行。",
    },
    "error.ollama_connect_short": {
        "ko": "Ollama에 연결할 수 없습니다 ({url}). `ollama serve` 실행 여부와 주소를 확인하세요.",
        "en": "Cannot reach Ollama ({url}). Check `ollama serve` and the address.",
        "ja": "Ollama に接続できません ({url})。`ollama serve` とアドレスを確認してください。",
        "zh": "无法连接 Ollama ({url})。请检查 `ollama serve` 和地址。",
    },
    "error.ollama_timeout": {
        "ko": "Ollama 응답 시간 초과 ({url}): {error}", "en": "Ollama timed out ({url}): {error}",
        "ja": "Ollama 応答タイムアウト ({url}): {error}", "zh": "Ollama 响应超时 ({url})：{error}",
    },
    "error.reply_timeout": {
        "ko": "응답 대기 시간이 초과되었습니다({seconds}초): {error}", "en": "Timed out after {seconds}s: {error}",
        "ja": "応答待ちがタイムアウトしました({seconds}秒): {error}", "zh": "等待回复超时({seconds} 秒)：{error}",
    },
    "error.tags_parse": {
        "ko": "/api/tags 응답을 해석할 수 없습니다: {error}", "en": "Cannot parse the /api/tags response: {error}",
        "ja": "/api/tags の応答を解釈できません: {error}", "zh": "无法解析 /api/tags 响应：{error}",
    },
    "error.model_not_found": {
        "ko": "{text} — `ollama list` 로 정확한 모델 이름을 확인하거나 `ollama pull <모델>` 하세요.",
        "en": "{text} — check the exact name with `ollama list` or run `ollama pull <model>`.",
        "ja": "{text} — `ollama list` で正しいモデル名を確認するか `ollama pull <モデル>` を実行してください。",
        "zh": "{text} — 请用 `ollama list` 确认准确的模型名，或运行 `ollama pull <模型>`。",
    },
    "error.image_unsupported": {
        "ko": "{text} — 이 모델은 사진을 못 봅니다. llava, gemma3, qwen2.5vl 같은 비전 모델로 바꾸세요.",
        "en": "{text} — this model cannot see images. Switch to a vision model such as llava, gemma3 or qwen2.5vl.",
        "ja": "{text} — このモデルは画像を見られません。llava・gemma3・qwen2.5vl などのビジョンモデルに変えてください。",
        "zh": "{text} — 此模型无法查看图像。请换用 llava、gemma3、qwen2.5vl 等视觉模型。",
    },
    "error.http_hint_401": {"ko": " — API 키가 올바르지 않습니다. ⚙ 설정에서 키를 확인하세요.", "en": " — invalid API key. Check it in ⚙ settings.", "ja": " — API キーが正しくありません。⚙ 設定で確認してください。", "zh": " — API 密钥无效。请在 ⚙ 设置中检查。"},
    "error.http_hint_403": {"ko": " — 이 키로는 해당 모델을 쓸 수 없습니다.", "en": " — this key cannot use that model.", "ja": " — このキーではそのモデルを使えません。", "zh": " — 此密钥无法使用该模型。"},
    "error.http_hint_404": {"ko": " — 모델 이름 또는 Base URL 을 확인하세요.", "en": " — check the model name or Base URL.", "ja": " — モデル名または Base URL を確認してください。", "zh": " — 请检查模型名或 Base URL。"},
    "error.http_hint_429": {"ko": " — 요청 한도/잔액을 확인하세요(무료 할당량 소진 가능).", "en": " — check your quota or balance (free tier may be exhausted).", "ja": " — リクエスト上限や残高を確認してください(無料枠の消費可能性)。", "zh": " — 请检查请求额度或余额(免费额度可能已用尽)。"},
    "error.no_body": {"ko": "(본문 없음)", "en": "(empty body)", "ja": "(本文なし)", "zh": "(无正文)"},
    "error.http": {"ko": "HTTP {status}: {message}{hint}", "en": "HTTP {status}: {message}{hint}", "ja": "HTTP {status}: {message}{hint}", "zh": "HTTP {status}: {message}{hint}"},
    "error.connect": {
        "ko": "{name} 서버에 연결할 수 없습니다 ({url}): {error}", "en": "Cannot reach the {name} server ({url}): {error}",
        "ja": "{name} サーバーに接続できません ({url}): {error}", "zh": "无法连接 {name} 服务器 ({url})：{error}",
    },
    "error.backend_timeout": {
        "ko": "{name} 응답 시간 초과({seconds}초): {error}", "en": "{name} timed out ({seconds}s): {error}",
        "ja": "{name} 応答タイムアウト({seconds}秒): {error}", "zh": "{name} 响应超时({seconds} 秒)：{error}",
    },
    "error.unsupported_backend": {"ko": "{name}: 지원하지 않는 백엔드입니다.", "en": "{name}: unsupported backend.", "ja": "{name}: 未対応のバックエンドです。", "zh": "{name}：不支持的后端。"},
    "error.need_openai_key": {
        "ko": "API 키가 없습니다. ⚙ 설정 → OpenAI 호환에 키를 입력하세요.", "en": "No API key. Enter one in ⚙ settings → OpenAI-compatible.",
        "ja": "API キーがありません。⚙ 設定 → OpenAI 互換で入力してください。", "zh": "没有 API 密钥。请在 ⚙ 设置 → OpenAI 兼容中填写。",
    },
    "error.need_anthropic_key": {
        "ko": "API 키가 없습니다. ⚙ 설정 → Anthropic Claude 에 키를 입력하세요.", "en": "No API key. Enter one in ⚙ settings → Anthropic Claude.",
        "ja": "API キーがありません。⚙ 設定 → Anthropic Claude で入力してください。", "zh": "没有 API 密钥。请在 ⚙ 设置 → Anthropic Claude 中填写。",
    },
    "error.empty_reply": {
        "ko": "모델이 빈 응답을 보냈습니다. 모델 선택/설정을 확인하세요.", "en": "The model returned an empty reply. Check the model and settings.",
        "ja": "モデルが空の応答を返しました。モデル選択・設定を確認してください。", "zh": "模型返回了空回复。请检查模型与设置。",
    },
    "error.anthropic": {"ko": "Anthropic 오류: {error}", "en": "Anthropic error: {error}", "ja": "Anthropic エラー: {error}", "zh": "Anthropic 错误：{error}"},
    "error.api": {"ko": "API 오류", "en": "API error", "ja": "API エラー", "zh": "API 错误"},
    "error.unknown": {"ko": "알 수 없는 오류", "en": "unknown error", "ja": "不明なエラー", "zh": "未知错误"},
    "error.internal": {"ko": "내부 오류: {error}", "en": "Internal error: {error}", "ja": "内部エラー: {error}", "zh": "内部错误：{error}"},
    "error.empty_command": {"ko": "빈 명령", "en": "empty command", "ja": "空のコマンド", "zh": "空命令"},
    "error.bad_file": {
        "ko": "이미지가 너무 큽니다({size}). {limit} 이하만 첨부하세요.",
        "en": "The image is too large ({size}). Attach files up to {limit}.",
        "ja": "画像が大きすぎます({size})。{limit} 以下にしてください。",
        "zh": "图片过大({size})。请附加 {limit} 以下的文件。",
    },

    # --- 도구 안내 ---
    "tool.no_capture": {
        "ko": "화면 캡처 도구가 없습니다. `sudo apt install scrot` (또는 gnome-screenshot / imagemagick) 후 다시 시도하세요.",
        "en": "No screen capture tool. Install one with `sudo apt install scrot` (or gnome-screenshot / imagemagick) and try again.",
        "ja": "画面キャプチャツールがありません。`sudo apt install scrot` (または gnome-screenshot / imagemagick) の後に再試行してください。",
        "zh": "没有截图工具。请执行 `sudo apt install scrot`(或 gnome-screenshot / imagemagick)后重试。",
    },
    "tool.no_gui_tools": {
        "ko": "마우스·키보드 제어 도구가 없습니다. `sudo apt install xdotool wmctrl` (deb 설치 시 자동으로 들어옵니다)",
        "en": "No mouse/keyboard control tools. `sudo apt install xdotool wmctrl` (installed automatically with the deb)",
        "ja": "マウス・キーボード制御ツールがありません。`sudo apt install xdotool wmctrl` (deb で自動的に入ります)",
        "zh": "没有鼠标/键盘控制工具。`sudo apt install xdotool wmctrl` (安装 deb 时自动安装)",
    },
    "tool.capture_failed": {"ko": "사용할 수 있는 화면 캡처 도구가 없습니다.", "en": "No usable screen capture tool.", "ja": "使用できる画面キャプチャツールがありません。", "zh": "没有可用的截图工具。"},
    "tool.capture_timeout": {"ko": "화면 캡처 시간 초과({seconds}초)", "en": "Screen capture timed out ({seconds}s)", "ja": "画面キャプチャがタイムアウト({seconds}秒)", "zh": "截图超时({seconds} 秒)"},
    "tool.capture_error": {"ko": "화면 캡처 실패", "en": "Screen capture failed", "ja": "画面キャプチャ失敗", "zh": "截屏失败"},
}

_current_language = DEFAULT_LANGUAGE
_language_lock = threading.Lock()


def set_language(lang) -> str:
    """UI 언어를 바꾼다. 모르는 값이면 한국어로 돌아간다."""
    global _current_language
    code = language_from_value(lang)
    with _language_lock:
        _current_language = code
    return code


def get_language() -> str:
    return _current_language


def language_from_value(value) -> str:
    """'ko' / '한국어 (ko)' / 'English (en)' 같은 값을 언어 코드로 바꾼다."""
    text = str(value or "").strip()
    if text in LANGUAGES:
        return text
    for code in LANGUAGES:
        if text == LANGUAGE_LABELS[code]:
            return code
    low = text.lower()
    for code in LANGUAGES:
        if low.endswith(f"({code})") or low == code:
            return code
    return DEFAULT_LANGUAGE


def language_label(code) -> str:
    return LANGUAGE_LABELS.get(language_from_value(code), LANGUAGE_LABELS[DEFAULT_LANGUAGE])


def tr(key: str, **fmt) -> str:
    """현재 언어로 UI 문자열을 가져온다. 없는 키는 키 이름을 그대로 돌려준다."""
    entry = TEXT.get(key)
    if not isinstance(entry, dict):
        return key
    text = entry.get(_current_language) or entry.get(DEFAULT_LANGUAGE) or entry.get("en") or key
    if fmt:
        try:
            return text.format(**fmt)
        except (KeyError, IndexError, ValueError):
            return text
    return text


PROVIDERS = ("ollama", "openai", "anthropic")


def provider_label(provider: str) -> str:
    code = str(provider or "").lower()
    if code not in PROVIDERS:
        code = "ollama"
    return tr(f"provider.{code}")


PROVIDER_LABELS = {name: TEXT[f"provider.{name}"][DEFAULT_LANGUAGE] for name in PROVIDERS}
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
DEFAULT_ANTHROPIC_BASE = "https://api.anthropic.com"

# 설정 파일 판. 1.1.1 에서 borderless 기본값(True → False)을 바꾸며 올렸다.
# 1.2.0 은 language/drawer 키를 더했지만 옛 값과 충돌하지 않아 판은 그대로 둔다
# (판을 올리면 1.1.1 이후 사용자가 직접 켠 borderless 값이 다시 초기화되기 때문).
CONFIG_REV = 2

# 서랍(자동 숨김) 기본값
DRAWER_TAB_WIDTH = 20       # 접혔을 때 화면 오른쪽 끝에 남는 탭 폭(px)
DRAWER_HANDLE_WIDTH = 16    # 펼쳐졌을 때 왼쪽 가장자리 핸들 폭(px) — 1.2.1 에서 12 → 16
DRAWER_HANDLE_WIDTH_LEGACY = 12  # 1.2.0 기본값. 1.2.1 에서 16 으로 넓히며 이 값만 옛 기본값으로 본다
DRAWER_ALPHA_IDLE = 0.25    # 탭이 쉬고 있을 때 투명도(-alpha 지원 시)
DRAWER_ALPHA_HOVER = 0.85   # 탭에 마우스가 올라왔을 때 투명도

DEFAULT_CONFIG = {
    "provider": "ollama",                                            # ollama | openai | anthropic
    "models": {"ollama": "", "openai": "gpt-4o-mini", "anthropic": "claude-3-5-haiku-latest"},
    "language": DEFAULT_LANGUAGE,     # ko | en | ja | zh (UI 언어. 기존 설정에는 없으므로 기본 ko)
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
    # 🧷 서랍(자동 숨김). 기본 켜짐 — 창 왼쪽 가장자리의 ▶ 로 오른쪽 끝 탭에 접는다.
    "drawer": True,
    "drawer_tab_width": DRAWER_TAB_WIDTH,
    "drawer_handle_width": DRAWER_HANDLE_WIDTH,
    "drawer_alpha_idle": DRAWER_ALPHA_IDLE,
    "drawer_alpha_hover": DRAWER_ALPHA_HOVER,
    # 모델 로드 진행률: 첫 토큰 전 대기 시간을 0→95% 로 보여주는 곡선의 시간 상수(초)
    "warmup_load_seconds": 3.0,
    "warmup_ready_seconds": 0.8,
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


def capture_install_hint() -> str:
    """캡처 도구가 없을 때의 안내(현재 언어)."""
    return tr("tool.no_capture")


def gui_tools_install_hint() -> str:
    return tr("tool.no_gui_tools")


# 예전 이름 호환(모듈 상수). 언어를 바꿔 가며 쓸 때는 위 함수를 쓴다.
CAPTURE_INSTALL_HINT = TEXT["tool.no_capture"][DEFAULT_LANGUAGE]
GUI_TOOLS_INSTALL_HINT = TEXT["tool.no_gui_tools"][DEFAULT_LANGUAGE]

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
    cfg["language"] = language_from_value(cfg.get("language"))
    cfg["drawer"] = as_bool(cfg.get("drawer"), bool(DEFAULT_CONFIG["drawer"]))
    try:
        cfg["max_screenshots"] = max(0, int(cfg.get("max_screenshots", 2)))
    except (TypeError, ValueError):
        cfg["max_screenshots"] = 2
    try:
        cfg["drawer_tab_width"] = min(48, max(8, int(cfg.get("drawer_tab_width", DRAWER_TAB_WIDTH))))
    except (TypeError, ValueError):
        cfg["drawer_tab_width"] = DRAWER_TAB_WIDTH
    try:
        handle_width = int(cfg.get("drawer_handle_width", DRAWER_HANDLE_WIDTH))
    except (TypeError, ValueError):
        handle_width = DRAWER_HANDLE_WIDTH
    if handle_width == DRAWER_HANDLE_WIDTH_LEGACY:
        # 1.2.0 까지의 기본값(12px)은 창틀 경계와 구분해 겨우 잠을 수 있는 폭이었다.
        # 사용자가 직접 고른 값이 아니라 저장된 옛 기본값이므로 1.2.1 에서 16px 로 넓힌다.
        handle_width = DRAWER_HANDLE_WIDTH
    cfg["drawer_handle_width"] = min(32, max(4, handle_width))
    for key, default in (("drawer_alpha_idle", DRAWER_ALPHA_IDLE), ("drawer_alpha_hover", DRAWER_ALPHA_HOVER)):
        try:
            cfg[key] = min(1.0, max(0.05, float(cfg.get(key, default))))
        except (TypeError, ValueError):
            cfg[key] = default
    for key, default in (("warmup_load_seconds", 3.0), ("warmup_ready_seconds", 0.8)):
        try:
            cfg[key] = min(60.0, max(0.1, float(cfg.get(key, default))))
        except (TypeError, ValueError):
            cfg[key] = default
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
            raise ValueError(tr("error.bad_file", size=human_size(size), limit=human_size(MAX_IMAGE_BYTES)))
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
# 모델 로드 진행률 (첫 토큰 전 대기 시간) — 순수 로직
# ---------------------------------------------------------------------------
def parse_ps_payload(payload) -> list[str]:
    """Ollama /api/ps 응답 → 지금 메모리에 올라온 모델 이름 목록."""
    names: list[str] = []
    if not isinstance(payload, dict):
        return names
    models = payload.get("models")
    if not isinstance(models, list):
        return names
    for item in models:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("model")
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def model_name_matches(loaded: str, wanted: str) -> bool:
    """'llama3.2' 와 'llama3.2:latest' 를 같은 모델로 본다."""
    a = (loaded or "").strip().lower()
    b = (wanted or "").strip().lower()
    if not a or not b:
        return False
    if a == b:
        return True
    if ":" not in a:
        a += ":latest"
    if ":" not in b:
        b += ":latest"
    return a == b


def stream_progress_percent(obj) -> float | None:
    """스트림 줄에서 실측 진행률(completed/total)을 꺼낸다. 없으면 None."""
    if not isinstance(obj, dict):
        return None
    try:
        total = float(obj.get("total"))
        completed = float(obj.get("completed"))
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    return max(0.0, min(100.0, completed / total * 100.0))


class WarmupTracker:
    """첫 토큰이 오기까지의 진행률을 부드럽게 계산한다(GUI·네트워크 없음).

    - Ollama /api/ps 로 이미 올라온 모델인지(loaded) 확인한 결과를 받아
      곡선의 시간 상수를 다르게 쓴다(로딩은 느리게, 준비만 되면 빠르게).
    - 실측 %(예: 모델 다운로드 진행률)가 들어오면 그것을 그대로 쓴다(feed).
    - 첫 토큰 전에는 ceiling(기본 95%)을 넘지 않아 “멈춘 100%”처럼 보이지 않는다.
    """

    def __init__(self, loaded=None, load_seconds: float = 3.0, ready_seconds: float = 0.8,
                 ceiling: float = 95.0, now=None):
        self.loaded = loaded if loaded in (True, False) else None
        self.load_seconds = max(0.1, float(load_seconds or 3.0))
        self.ready_seconds = max(0.1, float(ready_seconds or 0.8))
        self.ceiling = min(99.0, max(10.0, float(ceiling)))
        self.real_percent = None
        self._start = (now or time.monotonic)()
        self._lock = threading.Lock()

    # --- 실측 진행률 -----------------------------------------------------
    def feed(self, percent) -> None:
        """모델 다운로드 등에서 온 실측 %(0~100)를 기억한다(뒤로 가지 않음)."""
        try:
            value = float(percent)
        except (TypeError, ValueError):
            return
        if value < 0:
            return
        value = min(100.0, value)
        with self._lock:
            if self.real_percent is None or value > self.real_percent:
                self.real_percent = value

    def elapsed(self, now=None) -> float:
        return max(0.0, (now or time.monotonic)() - self._start)

    def percent(self, elapsed=None) -> int:
        with self._lock:
            real = self.real_percent
        if real is not None:
            return int(round(real))
        seconds = self.elapsed() if elapsed is None else max(0.0, float(elapsed))
        tau = self.load_seconds if self.loaded is False else self.ready_seconds
        value = self.ceiling * (1.0 - math.exp(-seconds / tau))
        return int(round(min(self.ceiling, max(0.0, value))))

    def stage(self) -> str:
        with self._lock:
            if self.real_percent is not None:
                return "pull"
        if self.loaded is False:
            return "load"
        if self.loaded is True:
            return "ready"
        return "wait"

    def label(self, elapsed=None) -> str:
        seconds = self.elapsed() if elapsed is None else max(0.0, float(elapsed))
        key = {
            "pull": "progress.pull",
            "load": "progress.load",
            "ready": "progress.ready",
            "wait": "progress.wait",
        }[self.stage()]
        return tr(key, percent=self.percent(seconds), seconds=int(seconds))

    def event(self, elapsed=None) -> dict:
        """GUI 로 보낼 진행률 이벤트."""
        seconds = self.elapsed() if elapsed is None else max(0.0, float(elapsed))
        return {
            "type": "progress",
            "percent": self.percent(seconds),
            "elapsed": round(seconds, 2),
            "stage": self.stage(),
            "text": self.label(seconds),
        }

    @classmethod
    def done_event(cls, elapsed: float = 0.0, stage: str = "done") -> dict:
        return {
            "type": "progress",
            "percent": 100,
            "elapsed": round(float(elapsed or 0.0), 2),
            "stage": stage,
            "text": tr("progress.done"),
        }


# ---------------------------------------------------------------------------
# 서랍(자동 숨김) — 순수 로직 + tkinter 없는 상태 기계
# ---------------------------------------------------------------------------
def drawer_tab_geometry(screen_w, screen_h, tab_width: int = DRAWER_TAB_WIDTH) -> str:
    """접혔을 때 화면 오른쪽 끝에 남는 얇은 탭의 geometry 문자열."""
    tab = max(8, int(tab_width or DRAWER_TAB_WIDTH))
    sh = max(1, int(screen_h))
    sw = max(0, int(screen_w))
    return f"{tab}x{sh}+{max(0, sw - tab)}+0"


def drawer_panel_geometry(screen_w, screen_h, width, offset: int = 0) -> str:
    """메인 패널을 화면 오른쪽 끝에 붙이는 geometry 문자열."""
    w = max(120, int(width))
    sh = max(1, int(screen_h))
    sw = max(0, int(screen_w))
    return f"{w}x{sh}+{max(0, sw - w + int(offset))}+0"


def drawer_alpha_for(hovering: bool, alpha_supported: bool,
                     idle: float = DRAWER_ALPHA_IDLE, hover: float = DRAWER_ALPHA_HOVER):
    """-alpha 지원 여부에 따른 탭 투명도. 미지원이면 None(불투명 폴백 스타일)."""
    if not alpha_supported:
        return None
    return float(hover if hovering else idle)


class DrawerController:
    """오른쪽 서랍 상태 기계. 실제 창 제어는 view 에게 맡겨 tkinter 없이 테스트한다.

    view 가 제공해야 하는 것:
      alpha_supported            - 반투명(-alpha) 지원 여부
      drawer_hide_panel()        - 메인 창 숨기기
      drawer_show_panel()        - 메인 창 다시 보이기(오른쪽 끝 배치)
      drawer_show_tab()          - 오른쪽 끝 탭 보이기
      drawer_hide_tab()          - 탭 숨기기
      drawer_set_tab_alpha(a)    - 탭 투명도(None = 폴백)
      drawer_set_tab_hover(on)   - 호버 스타일 전환
      drawer_focus_input()       - 펼칠 때 입력창 포커스 복원
      drawer_note(key, **fmt)    - 채팅창에 현재 언어로 안내 남기기
    """

    def __init__(self, view, enabled: bool = True, tab_width: int = DRAWER_TAB_WIDTH,
                 alpha_idle: float = DRAWER_ALPHA_IDLE, alpha_hover: float = DRAWER_ALPHA_HOVER):
        self.view = view
        self.enabled = bool(enabled)
        self.tab_width = max(8, int(tab_width or DRAWER_TAB_WIDTH))
        self.alpha_idle = float(alpha_idle)
        self.alpha_hover = float(alpha_hover)
        self.collapsed = False
        self.hovering = False

    # --- 상태 -----------------------------------------------------------
    @property
    def state(self) -> str:
        return "collapsed" if self.collapsed else "expanded"

    def _alpha_supported(self) -> bool:
        return bool(getattr(self.view, "alpha_supported", False))

    def set_enabled(self, enabled: bool, announce: bool = False) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            if self.collapsed:
                self.expand(announce=announce)
            self.view.drawer_hide_tab()
        else:
            self._apply_alpha(False)

    # --- 접기 / 펼치기 ---------------------------------------------------
    def collapse(self, announce: bool = True) -> bool:
        if not self.enabled:
            if announce:
                self.view.drawer_note("note.drawer_disabled")
            return False
        if self.collapsed:
            return False
        self.collapsed = True
        self.hovering = False
        self.view.drawer_show_tab()
        self.view.drawer_set_tab_hover(False)
        self._apply_alpha(False)
        self.view.drawer_hide_panel()
        if announce:
            self.view.drawer_note("note.drawer_collapsed")
        return True

    def expand(self, announce: bool = True) -> bool:
        if not self.collapsed:
            return False
        self.collapsed = False
        self.hovering = False
        self.view.drawer_hide_tab()
        self.view.drawer_show_panel()
        self.view.drawer_focus_input()
        if announce:
            self.view.drawer_note("note.drawer_expanded")
        return True

    def toggle(self, announce: bool = True) -> bool:
        return self.collapse(announce=announce) if not self.collapsed else self.expand(announce=announce)

    # --- 탭 호버 / 클릭 ---------------------------------------------------
    def _apply_alpha(self, hovering: bool):
        alpha = drawer_alpha_for(hovering, self._alpha_supported(), self.alpha_idle, self.alpha_hover)
        self.view.drawer_set_tab_alpha(alpha)
        return alpha

    def hover_tab(self, hovering: bool):
        """탭 위로 마우스가 들어오면 ◀ 가 선명해진다."""
        if not self.collapsed:
            return None
        self.hovering = bool(hovering)
        self.view.drawer_set_tab_hover(self.hovering)
        return self._apply_alpha(self.hovering)

    def click_tab(self) -> bool:
        return self.expand()

    def state_dict(self) -> dict:
        return {"state": self.state, "enabled": self.enabled, "hovering": self.hovering,
                "alpha_supported": self._alpha_supported()}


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
        # 스트림에서 실측 진행률(completed/total)이 오면 여기로 알려 준다(Session 이 연결).
        self.on_progress = None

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
            raise BackendError(tr("error.ollama_connect", url=self.base_url)) from exc
        except (TimeoutError, OSError) as exc:
            raise BackendError(tr("error.ollama_timeout", url=self.base_url, error=exc)) from exc
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except Exception as exc:
            raise BackendError(tr("error.tags_parse", error=exc)) from exc
        return parse_tags_payload(payload)

    def list_running(self) -> list[str]:
        """지금 메모리에 올라온 모델(/api/ps). 서버가 응답하지 않으면 BackendError."""
        req = urllib.request.Request(self._url("/api/ps"), method="GET")
        with urllib.request.urlopen(req, timeout=min(self.timeout, 1.5)) as resp:
            raw = resp.read()
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except Exception as exc:
            raise BackendError(tr("error.tags_parse", error=exc)) from exc
        return parse_ps_payload(payload)

    def is_model_loaded(self, model: str):
        """True(이미 메모리에 있음) / False(로딩 필요) / None(모르겠음). 진행률 곡선에 쓰인다."""
        if not model:
            return None
        try:
            running = self.list_running()
        except Exception:
            return None
        return any(model_name_matches(name, model) for name in running)


    def chat_stream(self, model: str, messages: list, options: dict = None, cancel=None):
        if not model:
            raise BackendError(tr("error.no_model"))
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
                    self._feed_progress(obj)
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
            raise BackendError(tr("error.ollama_connect_short", url=self.base_url)) from exc
        except (TimeoutError, OSError) as exc:
            raise BackendError(tr("error.reply_timeout", seconds=int(self.timeout), error=exc)) from exc

    def _feed_progress(self, obj: dict):
        """스트림 줄에 completed/total 같은 실측 진행률이 있으면 콜백으로 넘긴다."""
        if not isinstance(obj, dict) or self.on_progress is None:
            return
        percent = stream_progress_percent(obj)
        if percent is None:
            return
        try:
            self.on_progress(percent)
        except Exception:
            pass


def _explain_error(message: str) -> str:
    text = message or ""
    low = text.lower()
    if "not found" in low and "model" in low:
        return tr("error.model_not_found", text=text)
    if "does not support images" in low or ("image" in low and "support" in low):
        return tr("error.image_unsupported", text=text)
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
        hint = tr("error.http_hint_401")
    elif status == 403:
        hint = tr("error.http_hint_403")
    elif status == 404:
        hint = tr("error.http_hint_404")
    elif status == 429:
        hint = tr("error.http_hint_429")
    return tr("error.http", status=status, message=message or tr("error.no_body"), hint=hint)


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
            raise BackendError(tr("error.connect", name=self.name, url=url,
                                  error=getattr(exc, "reason", exc))) from exc
        except (TimeoutError, OSError) as exc:
            raise BackendError(tr("error.backend_timeout", name=self.name,
                                  seconds=int(self.timeout), error=exc)) from exc

    def list_models(self) -> list:
        return []

    def chat_stream(self, model, messages, options=None, cancel=None):
        raise BackendError(tr("error.unsupported_backend", name=self.name))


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
            raise BackendError(tr("error.no_model"))
        if not self.api_key:
            raise BackendError(tr("error.need_openai_key"))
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
                    raise BackendError(text or tr("error.api"))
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
            raise BackendError(tr("error.no_model"))
        if not self.api_key:
            raise BackendError(tr("error.need_anthropic_key"))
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
                    raise BackendError(tr("error.anthropic", error=str(err.get("message") or err)))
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
def status_line(exit_code: int, timed_out: bool = False, duration: float = 0.0) -> str:
    """[종료코드 0 · 0.02s] 같은 한 줄 상태 표시(현재 언어)."""
    return tr(
        "note.exit_code",
        code=exit_code,
        timed_out=tr("note.timed_out_tag") if timed_out else "",
        duration=float(duration or 0.0),
    )


@dataclass
class CommandResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    duration: float = 0.0

    def display(self, max_chars: int = MAX_OUTPUT_CHARS) -> str:
        head = status_line(self.exit_code, self.timed_out, self.duration)
        parts = [head]
        out = (self.stdout or "").rstrip()
        err = (self.stderr or "").rstrip()
        if out:
            parts.append("stdout:\n" + out)
        if err:
            parts.append("stderr:\n" + err)
        if not out and not err:
            parts.append(tr("note.no_output"))
        return truncate_output("\n".join(parts), max_chars)

    def to_model_text(self, command: str, max_chars: int = MAX_MODEL_OUTPUT_CHARS) -> str:
        return truncate_output(f"[명령] {command}\n{self.display(max_chars)}", max_chars)


# ---------------------------------------------------------------------------
# sudo 암호 (GUI 에는 터미널이 없다 — 1.2.2)
# ---------------------------------------------------------------------------
# 명령의 시작이나 구분자(;, &&, |, 괄호) 뒤에 오는 sudo 만 본다.
# `echo "sudo ..."` 처럼 인용부호 안에 든 말에는 암호 창을 띄우지 않는다.
_SUDO_RE = re.compile(r"(?:^|[;&|(`\n])\s*sudo(?:\s|$)", re.MULTILINE)
ASKPASS_DIR_PREFIX = "ai-bar-askpass-"
SUDO_PASSWORD_TTL = 300.0     # 같은 암호를 다시 묻지 않는 시간(초, 메모리에만)
SUDO_PROMPT_TIMEOUT = 180.0   # 암호 창을 기다리는 최대 시간(초)


def uses_sudo(command: str) -> bool:
    """명령이 sudo 로 시작하거나 &&·;·| 뒤에서 sudo 를 부르는지."""
    return bool(command and _SUDO_RE.search(command))


def looks_like_sudo_password_error(stderr: str) -> bool:
    """sudo 가 터미널·askpass 없이 암호를 못 읽어 실패했는지(한국어·영어 메시지)."""
    text = (stderr or "").lower()
    if "sudo" not in text:
        return False
    markers = (
        "a terminal is required", "no askpass program", "a password is required",
        "암호를", "터미널이 필요", "askpass",
    )
    return any(marker in text for marker in markers)


def write_askpass_helper(password: str) -> str:
    """sudo 가 암호를 받아 갈 임시 도우미 스크립트를 만든다(0700, 실행 직후 삭제).

    sudo 는 환경 변수를 지우고 자식만 띄우므로, 암호는 스크립트 안에 넣는다 대신
    폴더와 파일을 모두 소유자만 읽을 수 있게 만들고 ShellRunner 가 finally 에서 지운다.
    """
    folder = tempfile.mkdtemp(prefix=ASKPASS_DIR_PREFIX)
    path = os.path.join(folder, "askpass.sh")
    script = "#!/bin/sh\nprintf '%s\\n' " + shlex.quote(password or "") + "\n"
    try:
        os.chmod(folder, 0o700)
    except Exception:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o700)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(script)
    try:
        os.chmod(path, 0o700)
    except Exception:
        pass
    return path


def remove_askpass_helper(path) -> None:
    """도우미 스크립트와 그 폴더를 지운다(남기지 않는다)."""
    if not path:
        return
    try:
        os.remove(path)
    except Exception:
        pass
    try:
        os.rmdir(os.path.dirname(path))
    except Exception:
        pass


class ShellRunner:
    """셸 명령을 실행한다(터미널 없이, stdin 은 DEVNULL).

    1.2.2 — sudo: GUI 앱에는 터미널이 없어 `sudo` 가 암호를 못 읽고
    "sudo: 암호를 읽으려면 터미널이 필요합니다" 로 실패했다. askpass(암호를 물어보는
    함수)를 넘겨 주면, sudo 명령이 암호를 기다릴 때 그 함수로 암호를 받아
    `SUDO_ASKPASS` 도우미로 넘긴다. 도우미 스크립트는 실행 직후 지우고,
    암호는 메모리에만 둔다(설정 파일에 저장하지 않는다).
    """

    def __init__(self, timeout: float = 120.0, cwd: str = None, askpass=None, which=None):
        self.timeout = float(timeout)
        self.cwd = cwd
        self.askpass = askpass      # (command) -> 암호 문자열 | None. 없으면 예전처럼 실행만
        self._which = which         # 테스트 주입용: 이름 -> 경로(없으면 shutil.which)

    # --- sudo 암호 -------------------------------------------------------
    def _has(self, name: str) -> bool:
        finder = self._which or shutil.which
        try:
            return bool(finder(name))
        except Exception:
            return False

    def sudo_needs_password(self) -> bool:
        """`sudo -n true` 가 실패하면 암호가 필요하다고 본다(터미널 없이 확인)."""
        if not self._has("sudo"):
            return False
        try:
            proc = subprocess.run(["sudo", "-n", "true"], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=5)
            return int(proc.returncode) != 0
        except Exception:
            return False

    def _ask_password(self, command: str):
        if self.askpass is None:
            return None
        try:
            value = self.askpass(command)
        except Exception:
            return None
        value = str(value or "")
        return value or None

    # --- 실행 ------------------------------------------------------------
    def run(self, command: str, timeout: float = None) -> CommandResult:
        command = (command or "").strip()
        if not command:
            return CommandResult(2, "", tr("error.empty_command"), False, 0.0)
        password = None
        wants_sudo = self.askpass is not None and uses_sudo(command)
        if wants_sudo and self.sudo_needs_password():
            password = self._ask_password(command)
        result = self._execute(command, timeout, password=password)
        if wants_sudo and password is None and looks_like_sudo_password_error(result.stderr):
            # 예상과 달리 암호를 못 받았다는 오류가 나오면 한 번 더 기회를 준다
            password = self._ask_password(command)
            if password:
                result = self._execute(command, timeout, password=password)
        return result

    def _execute(self, command: str, timeout: float = None, password: str = None) -> CommandResult:
        env = dict(os.environ)
        env.setdefault("PAGER", "cat")
        env.setdefault("GIT_PAGER", "cat")
        env["TERM"] = env.get("TERM") or "dumb"
        helper = None
        if password:
            helper = write_askpass_helper(password)
            env["SUDO_ASKPASS"] = helper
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
        finally:
            remove_askpass_helper(helper)


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _short_text(text, limit: int = 80) -> str:
    """한 줄 미리보기용 짧은 문자열(줄바꿈은 공백으로)."""
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)] + "…"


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
            return -1, tr("tool.capture_timeout", seconds=int(self.timeout))
        except Exception as exc:
            return -1, f"{type(exc).__name__}: {exc}"

    def capture(self, path: str = None) -> dict:
        """{'ok': True, 'path', 'tool', 'bytes', 'b64'} 또는 {'ok': False, 'error', 'hint'}"""
        tools = self.tools()
        if not tools:
            return {"ok": False, "error": tr("tool.capture_failed"), "hint": capture_install_hint()}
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
        return {"ok": False, "error": "; ".join(errors) or tr("tool.capture_error"), "hint": capture_install_hint()}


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
                 capture=None, max_screenshots: int = 2, warm_check=None,
                 progress_interval: float = 0.15, warmup_load_seconds: float = 3.0,
                 warmup_ready_seconds: float = 0.8):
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
        # 모델 로드 진행률 — 첫 토큰 전 대기 이벤트(progress)를 내보낸다
        self.warm_check = warm_check          # () -> True/False/None (None 이면 백엔드에 묻는다)
        self.progress_interval = max(0.02, float(progress_interval or 0.15))
        self.warmup_load_seconds = max(0.1, float(warmup_load_seconds or 3.0))
        self.warmup_ready_seconds = max(0.1, float(warmup_ready_seconds or 0.8))
        self.messages: list[dict] = []
        # 모델이 방금 응답했으면 메모리에 올라와 있다 — /api/ps 를 매번 묻지 않도록 기억해 둔다
        self._loaded_hint: dict[str, tuple[bool, float]] = {}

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

    # --- 모델 로드 진행률 --------------------------------------------------
    def _warmup_tracker(self) -> WarmupTracker:
        """이번 턴의 진행률 추적기. /api/ps 로 이미 올라온 모델인지 먼저 본다."""
        loaded = None
        model = self.model
        hint = self._loaded_hint.get(model)
        if hint and hint[0] and (time.monotonic() - hint[1]) < 120.0:
            loaded = True  # 방금 이 모델로 응답을 받았다 → 다시 묻지 않는다
        else:
            check = self.warm_check
            if check is None:
                probe = getattr(self.client, "is_model_loaded", None)
                if callable(probe):
                    check = lambda: probe(model)  # noqa: E731
            if check is not None:
                try:
                    loaded = check()
                except Exception:
                    loaded = None
                if loaded not in (True, False):
                    loaded = None
        return WarmupTracker(loaded=loaded, load_seconds=self.warmup_load_seconds,
                             ready_seconds=self.warmup_ready_seconds)

    def _start_stream(self, cancel, tracker: WarmupTracker) -> queue.Queue:
        """모델 스트림을 별도 스레드에서 읽어 큐로 넘긴다.

        첫 토큰을 기다리는 동안 본 루프가 멈추지 않고 진행률을 내보낼 수 있게 한다.
        """
        out: queue.Queue = queue.Queue()
        client = self.client
        model = self.model
        messages = self.payload_messages()
        options = dict(self.options)
        previous = getattr(client, "on_progress", None)
        if hasattr(client, "on_progress"):
            client.on_progress = tracker.feed  # 실측 %(모델 다운로드 등) 연결

        def produce():
            try:
                stream = client.chat_stream(model, messages, options=options, cancel=cancel)
                for piece in stream:
                    out.put(("delta", piece))
            except BaseException as exc:  # BackendError 포함 — 본 루프에서 그대로 처리
                out.put(("error", exc))
            finally:
                if hasattr(client, "on_progress"):
                    client.on_progress = previous
                out.put(("end", None))

        threading.Thread(target=produce, daemon=True).start()
        return out

    def _converse(self, cancel, allow_exec: bool, runs_left: int, shots_left: int = 0):
        while True:
            if cancel is not None and cancel.is_set():
                yield {"type": "cancelled"}
                return
            full = ""
            tracker = self._warmup_tracker()
            stream_queue = self._start_stream(cancel, tracker)
            failure = None
            started = False
            shown = False
            while True:
                try:
                    kind, payload = stream_queue.get(timeout=self.progress_interval)
                except queue.Empty:
                    if cancel is not None and cancel.is_set():
                        break
                    if not started:
                        shown = True
                        yield tracker.event()  # 모델 불러오는 중… 65% (4s)
                    continue
                if kind == "delta":
                    if not started:
                        started = True
                        self._loaded_hint[self.model] = (True, time.monotonic())
                        if shown:
                            yield WarmupTracker.done_event(tracker.elapsed())
                    full += payload
                    yield {"type": "delta", "text": payload}
                    if cancel is not None and cancel.is_set():
                        break
                    continue
                if kind == "error":
                    failure = payload
                    break
                break  # end

            if failure is not None:
                if full.strip():
                    self.append_assistant(full)
                if isinstance(failure, BackendError):
                    yield {"type": "error", "text": str(failure)}
                elif isinstance(failure, BaseException):
                    yield {"type": "error", "text": f"{type(failure).__name__}: {failure}"}
                else:
                    yield {"type": "error", "text": str(failure)}
                return
            if cancel is not None and cancel.is_set():
                if full.strip():
                    self.append_assistant(full)
                yield {"type": "cancelled"}
                return
            if not full.strip():
                yield {"type": "error", "text": tr("error.empty_reply")}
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
                yield {"type": "note", "text": tr("note.screenshot_ignored")}
                return
            if self.capture is None:
                yield {"type": "screenshot_failed", "text": tr("note.screenshot_not_ready"),
                       "hint": capture_install_hint()}
                return
            if shots_left <= 0:
                yield {"type": "screenshot_limit", "text": tr("note.screenshot_limit")}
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
                hint = shot.get("hint") or capture_install_hint()
                yield {"type": "screenshot_failed", "text": shot.get("error") or tr("error.unknown"), "hint": hint}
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


class _Tooltip:
    """아이콘만 있는 버튼 위에 마우스를 올리면 뜨는 아주 작은 안내말(현재 언어).

    글자는 보여 줄 때마다 tr() 로 읽어 오므로 언어를 바꿔도 따로 손볼 것이 없다.

    1.2.2 — 툴팁이 사라지지 않던 문제: 살아 있는 툴팁을 전역(_active)으로 추적하고,
    새 툴팁을 띄울 때 · 포커스를 잃을 때 · 창이 접힐 때 · 버튼을 누를 때
    hide_all() 로 모든 툴팁 창을 바로 지운다. 예약(after)도 함께 취소해
    마우스가 떠난 뒤에 늦게 뜨는 일이 없다.
    """

    _active: "weakref.WeakSet" = weakref.WeakSet()

    def __init__(self, widget, key: str, font=None, delay: int = 700):
        self.widget = widget
        self.key = key
        self.font = font
        self.delay = int(delay)
        self.window = None
        self._pointer = None
        self._after_id = None
        self._active.add(self)
        # <Leave>·<ButtonPress>·<Unmap>·<Destroy> 어느 경우에도 스스로 지운다.
        for sequence, handler in (("<Enter>", self._schedule), ("<Leave>", self.hide),
                                  ("<ButtonPress>", self.hide), ("<Unmap>", self.hide),
                                  ("<Destroy>", self.hide)):
            try:
                widget.bind(sequence, handler, add="+")
            except Exception:
                pass

    # --- 전역 추적 --------------------------------------------------------
    @classmethod
    def active_count(cls) -> int:
        return len(cls._active)

    @classmethod
    def show_count(cls) -> int:
        return sum(1 for tip in list(cls._active) if tip.window is not None)

    @classmethod
    def hide_all(cls, except_=None) -> None:
        """떠 있거나 예약된 모든 툴팁을 지운다(창 접기·포커스 이동·새 툴팁 표시 때)."""
        for tip in list(cls._active):
            if tip is except_:
                continue
            tip.hide()

    # --- 내부 ------------------------------------------------------------
    @property
    def text(self) -> str:
        return tr(self.key)

    def _schedule(self, event=None):
        if event is not None and getattr(event, "x_root", None) is not None:
            self._pointer = (int(event.x_root), int(event.y_root))
        self._cancel_pending()
        try:
            self._after_id = self.widget.after(self.delay, self._show)
        except Exception:
            self._after_id = None
        return None

    def _cancel_pending(self):
        """예약된 툴팁 표시를 취소한다(뒤늦게 뜨는 현상 방지)."""
        if self._after_id is None:
            return
        try:
            self.widget.after_cancel(self._after_id)
        except Exception:
            pass
        self._after_id = None

    def _alive(self) -> bool:
        """위젯이 아직 살아 있고 화면에 보이는지 — 접힌(withdraw) 창 위에는 띄우지 않는다."""
        node = self.widget
        for _ in range(8):          # 위젯 → 창 → 루트까지(접힌 창 안의 위젯은 표시되지 않는다)
            if node is None:
                break
            for name in ("winfo_exists", "winfo_viewable"):
                probe = getattr(node, name, None)
                if not callable(probe):
                    continue
                try:
                    if not probe():
                        return False
                except Exception:
                    return False
            if self._is_toplevel(node):
                break               # 창(Toplevel)은 부모 창과 별개로 보인다(서랍 탭처럼)
            node = getattr(node, "master", None)
        return True

    @staticmethod
    def _is_toplevel(widget) -> bool:
        try:
            return isinstance(widget, (tk.Toplevel, tk.Tk))
        except Exception:
            return False

    def _position(self):
        """포인터 근처에 띄운다(전체 높이 핸들처럼 아래로 넘치는 경우 대비 + 화면 밖으로 안 나가게)."""
        if self._pointer:
            x, y = self._pointer[0] + 14, self._pointer[1] + 18
        else:
            try:
                x = int(self.widget.winfo_rootx()) + 14
                y = int(self.widget.winfo_rooty()) + 22
            except Exception:
                x = y = 0
        try:
            sw = int(self.widget.winfo_screenwidth()) or 1920
            sh = int(self.widget.winfo_screenheight()) or 1080
            x = max(0, min(x, sw - 220))
            y = max(0, min(y, sh - 40))
        except Exception:
            pass
        return x, y

    def _show(self, event=None):
        self._after_id = None
        type(self).hide_all(except_=self)  # 다른 툴팁은 같이 남기지 않는다
        self.hide()                        # 내 예약·이전 창도 먼저 정리
        if not self._alive():
            return None
        try:
            x, y = self._position()
            win = tk.Toplevel(self.widget)
            win.overrideredirect(True)
            win.configure(bg=PANEL_DARK)
            try:
                win.attributes("-topmost", True)
            except Exception:
                pass
            win.geometry(f"+{x}+{y}")
            label = tk.Label(win, text=self.text, bg=PANEL_DARK, fg=FG, font=self.font,
                             bd=0, padx=6, pady=3)
            label.pack()
            for sequence in ("<ButtonPress>", "<Enter>"):
                try:
                    win.bind(sequence, self.hide, add="+")
                except Exception:
                    pass
            self.window = win
        except Exception:
            self.window = None
        return self.window

    def hide(self, event=None):
        """예약을 취소하고 툴팁 창을 지운다."""
        self._cancel_pending()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None
        return None

    # 예전 이름(테스트·기존 코드 호환)
    _hide = hide


_COMMAND_BLOCK_CLASS = None


def command_block_class():
    """CommandBlock 클래스를 처음 쓸 때 만든다.

    tkinter 는 GUI 실행 시점에만 로드되므로(main() 이 ai_bar.tk 를 채운다) 모듈을
    읽는 순간에는 tk 가 None 이다 — 클래스 상속은 실제로 필요할 때 한다.
    """
    global _COMMAND_BLOCK_CLASS
    if _COMMAND_BLOCK_CLASS is not None:
        return _COMMAND_BLOCK_CLASS
    if tk is None:
        raise AttributeError("CommandBlock 은 tkinter 가 로드된 뒤에 만들 수 있습니다")

    class CommandBlock(tk.Text):
        """읽기 전용 명령어 블록 — 드래그 선택과 Ctrl+C 복사가 된다.

        1.2.2 이전에는 명령어(`$ xdotool ...`)를 채팅창의 색 태그나 tk.Label 로 그려서,
        회색 본문은 선택되는데 노란 명령어는 드래그 선택·복사가 안 됐다(클릭이 입력창으로
        포커스를 넘기고, 비활성 Text 는 클릭으로 포커스를 받지 못했기 때문).
        이제 명령어마다 "disabled" 상태의 Text 위젯을 넣고 클릭할 때 그 위젯에 포커스를
        주므로, 본문과 똑같이 선택해 Ctrl+C(또는 우클릭 → 선택 복사)할 수 있다.
        """

        MAX_LINES = 14
        is_command_block = True   # _on_window_click 이 isinstance 없이 알아보는 표시

        def __init__(self, master, command: str, font=None, width_chars: int = 46, **kw):
            self.command = command or ""
            self._text = "$ " + self.command
            self._width_chars = max(12, int(width_chars or 46))
            options = dict(
                height=self.estimate_lines(self._text, self._width_chars),
                width=self._width_chars,
                bg=CMD_BG, fg=CMD_FG, bd=0, highlightthickness=1,
                highlightbackground="#3a3f47", highlightcolor=ACCENT,
                wrap="char", padx=6, pady=3, font=font or ("TkFixedFont", 9),
                cursor="xterm", takefocus=1, exportselection=True,
            )
            options.update(kw)
            super().__init__(master, **options)
            self._lines = int(options.get("height") or 1)
            self.insert("1.0", self._text)
            self.configure(state="disabled")
            self.bind("<Button-1>", self._focus_self, add="+")
            self.bind("<Control-c>", self._copy_event, add="+")
            self.bind("<Control-C>", self._copy_event, add="+")
            self.bind("<Button-3>", self._popup, add="+")
            self.bind("<Configure>", self._fit_height, add="+")

        # --- 내용/높이 --------------------------------------------------------
        @classmethod
        def estimate_lines(cls, text: str, width_chars: int) -> int:
            """줄바꿈을 고려한 대략의 표시 줄 수(실제 Tk 에서는 <Configure> 때 다시 맞춘다)."""
            width = max(8, int(width_chars or 46))
            lines = 0
            for part in (text or "").split("\n"):
                lines += max(1, math.ceil(len(part) / width))
            return max(1, min(int(lines), cls.MAX_LINES))

        def _fit_height(self, event=None):
            """위젯 폭에 맞춰 실제 줄 수로 높이를 다시 잡는다(넘치면 스크롤)."""
            try:
                counted = self.count("1.0", "end-1c", "displaylines")
                lines = int(counted[0] if isinstance(counted, (tuple, list)) else counted)
            except Exception:
                return None
            lines = max(1, min(lines, self.MAX_LINES))
            if lines == self._lines:
                return None
            self._lines = lines
            try:
                self.configure(height=lines)
            except Exception:
                pass
            return None

        # --- 선택/복사 --------------------------------------------------------
        def text_content(self) -> str:
            """보이는 글자(테스트·복사용)."""
            try:
                return self.get("1.0", "end-1c")
            except Exception:
                return self._text

        def _focus_self(self, event=None):
            """클릭하면 이 블록이 포커스를 가져간다 → 드래그 선택 뒤 Ctrl+C 가 동작한다."""
            try:
                self.focus_force()
            except Exception:
                try:
                    self.focus_set()
                except Exception:
                    pass
            return None

        def copy_selection(self) -> str:
            try:
                text = self.get("sel.first", "sel.last")
            except Exception:
                text = ""
            if text:
                self._to_clipboard(text)
            return text

        def copy_all(self) -> str:
            text = self.text_content()
            if text:
                self._to_clipboard(text)
            return text

        def _to_clipboard(self, text: str):
            try:
                self.clipboard_clear()
                self.clipboard_append(text)
            except Exception:
                pass

        def _copy_event(self, event=None):
            self.copy_selection()
            return "break"

        def _popup(self, event):
            """우클릭 메뉴 — 선택 복사 / 전체 복사."""
            try:
                menu = tk.Menu(self, tearoff=0, bg=PANEL, fg=FG,
                               activebackground=ACCENT, activeforeground="white")
                menu.add_command(label=tr("menu.copy_selection"), command=self.copy_selection)
                menu.add_command(label=tr("menu.copy_all"), command=self.copy_all)
                menu.tk_popup(getattr(event, "x_root", 0), getattr(event, "y_root", 0))
            except Exception:
                pass
            return None

    _COMMAND_BLOCK_CLASS = CommandBlock
    return _COMMAND_BLOCK_CLASS


_COPY_BUTTON_CLASS = None
COPY_ROW_HEIGHT = 20          # 답변 아래 복사 아이콘 줄의 높이(px)


def copy_button_class():
    """CopyButton 클래스 — 답변 한 개를 통째로 복사하는 단색 선형 아이콘(1.2.3).

    컬러 이모지(📋) 대신 GTK 의 `edit-copy-symbolic` 같은 **단색 선 모양**을
    작은 캔버스에 직접 그린다(테마·폰트·이모지 폰트에 따라 모양이 달라지지 않고,
    어떤 배포판에서도 같은 모습으로 나온다).
      · 평소: 회색(MUTED) 두 장의 겹친 종이   · 마우스를 올리면: 밝게(FG)
      · 누르면: 클립보드에 답변 전체 복사 → 잠깐 초록 체크(OK_FG) 후 원래대로

    위젯 생성은 tkinter 가 로드된 뒤에만 할 수 있어 클래스를 미리 만들지 않는다
    (CommandBlock 과 같은 방식).
    """
    global _COPY_BUTTON_CLASS
    if _COPY_BUTTON_CLASS is not None:
        return _COPY_BUTTON_CLASS
    if tk is None:
        raise AttributeError("CopyButton 은 tkinter 가 로드된 뒤에 만들 수 있습니다")

    class CopyButton(tk.Canvas):
        """단색 복사 아이콘 — 한 번 누르면 self.text 전체를 클립보드로 넣는다."""

        SIZE = 18                 # 아이콘 상자(px)
        STROKE = 1.2              # 선 굵기(단색 선형)
        DONE_MS = 1100            # 복사 후 체크를 보여 주는 시간
        is_copy_button = True     # _on_window_click 이 isinstance 없이 알아보는 표시

        def __init__(self, master, text: str = "", bg=BG, fg=MUTED, hover=FG, done=OK_FG,
                     on_copy=None, **kw):
            self.text = text or ""
            self._bg = bg
            self._fg = fg
            self._hover = hover
            self._done = done
            self._on_copy = on_copy
            self._hovering = False
            self._copied = False
            self._after_id = None
            self._items = []
            options = dict(width=self.SIZE, height=self.SIZE, bg=bg, bd=0,
                           highlightthickness=0, cursor="hand2", takefocus=0)
            options.update(kw)
            super().__init__(master, **options)
            self._draw()
            self.bind("<Button-1>", self._on_click, add="+")
            self.bind("<Enter>", self._on_enter, add="+")
            self.bind("<Leave>", self._on_leave, add="+")

        # --- 모양 --------------------------------------------------------
        def color(self) -> str:
            if self._copied:
                return self._done
            return self._hover if self._hovering else self._fg

        def _draw(self):
            """아이콘을 다시 그린다 — 겹친 종이 두 장(복사) 또는 체크(복사됨)."""
            try:
                self.delete("icon")
            except Exception:
                pass
            self._items = []
            color = self.color()
            if self._copied:
                self._items.append(self.create_line(4, 9.5, 7.5, 13, 14.5, 4.5, fill=color,
                                                    width=1.8, capstyle="round",
                                                    joinstyle="round", tags="icon"))
                return self._items
            # 뒤 종이 — 앞 종이가 덮이지 않는 위·오른쪽만 보인다
            self._items.append(self.create_rectangle(6, 2.5, 15, 11.5, outline=color,
                                                     width=self.STROKE, tags="icon"))
            # 앞 종이 — 배경색으로 채워 뒤 종이와 겹친 부분을 가린다
            self._items.append(self.create_rectangle(3, 6, 12, 15, outline=color,
                                                     width=self.STROKE, fill=self._bg,
                                                     tags="icon"))
            return self._items

        def _on_enter(self, event=None):
            self._hovering = True
            self._draw()
            return None

        def _on_leave(self, event=None):
            self._hovering = False
            self._draw()
            return None

        # --- 복사 --------------------------------------------------------
        def text_content(self) -> str:
            return self.text

        def _to_clipboard(self, text: str):
            try:
                self.clipboard_clear()
                self.clipboard_append(text)
            except Exception:
                pass

        def copy(self) -> str:
            """답변 전체를 클립보드로 넣고 잠깐 체크 표시로 바꾼다."""
            text = self.text_content()
            if text:
                self._to_clipboard(text)
            self._copied = True
            self._draw()
            if callable(self._on_copy):
                try:
                    self._on_copy(text)
                except Exception:
                    pass
            self._schedule_reset()
            return text

        def _schedule_reset(self):
            if self._after_id is not None:
                try:
                    self.after_cancel(self._after_id)
                except Exception:
                    pass
                self._after_id = None
            try:
                self._after_id = self.after(self.DONE_MS, self._reset_icon)
            except Exception:
                self._after_id = None

        def _reset_icon(self):
            self._after_id = None
            self._copied = False
            self._draw()
            return None

        def _on_click(self, event=None):
            self.copy()
            return "break"

    _COPY_BUTTON_CLASS = CopyButton
    return _COPY_BUTTON_CLASS


def __getattr__(name):
    """`ai_bar.CommandBlock` 로도 꺼낼 수 있게(테스트·기존 코드 호환)."""
    if name == "CommandBlock":
        return command_block_class()
    if name == "CopyButton":
        return copy_button_class()
    raise AttributeError(name)


class AIBarApp:
    def __init__(self, root, cfg: dict):
        self.root = root
        self.cfg = dict(DEFAULT_CONFIG)
        self.cfg.update(cfg or {})
        self.cfg = normalize_config(self.cfg)
        set_language(self.cfg.get("language"))
        self.backend = make_backend(self.cfg)
        self.runner = ShellRunner(timeout=float(self.cfg.get("command_timeout", 120)),
                                  askpass=self._ask_sudo_password)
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
            progress_interval=0.15,
            warmup_load_seconds=float(self.cfg.get("warmup_load_seconds", 3.0)),
            warmup_ready_seconds=float(self.cfg.get("warmup_ready_seconds", 0.8)),
        )
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.busy = False
        self.attachments: list[dict] = []
        self.model_cache: list[str] = []
        self._ai_open = False
        self._drag = None
        # 명령어 블록(선택·복사 가능한 Text) — 새 대화에서 함께 지운다
        self._command_blocks: list[CommandBlock] = []
        # 지금 스트리밍 중인 답변의 글자(모델이 보낸 그대로) — 끝나면 복사 아이콘에 붙인다
        self._answer: list[str] = []
        # 답변 아래 복사 아이콘 줄 [(frame, button)] — 채팅창 폭이 바뀌면 함께 맞춘다
        self._copy_rows: list[tuple] = []
        # sudo 암호: 메모리에만, 5분까지 재사용(파일로 저장하지 않는다)
        self._sudo_password = None
        self._sudo_password_time = 0.0
        self._sudo_wait = None
        self._sudo_dialog = None
        self._sudo_cancel = None
        self._sudo_entry_var = None
        # 🧷 서랍 상태 / 반투명(-alpha) 지원 여부는 실제 창에서 한 번만 시험한다
        self._alpha_supported = None
        self.tab_window = None
        self.tab_label = None
        self.tab_tip = None
        self.tab_tips = []
        self.edge = None
        self.edge_btn = None
        self.collapse_btn = None
        # 탭 창의 -alpha 가 실제로 먹히는지(_set_tab_alpha 가 갱신). 미지원 폴백 판단에 쓴다
        self._tab_alpha_ok = None
        # ▶ 가 화면에 배치되어 있는지 — 실제 tkinter 위젯에는 .packed 같은 속성이 없다.
        # (winfo_manager() 로도 알 수 있지만, 같은 값을 두 곳에 두지 않게 플래그를 정본으로 둔다)
        self._edge_btn_shown = False
        self.drawer = DrawerController(
            self,
            enabled=bool(self.cfg.get("drawer")),
            tab_width=int(self.cfg.get("drawer_tab_width", DRAWER_TAB_WIDTH)),
            alpha_idle=float(self.cfg.get("drawer_alpha_idle", DRAWER_ALPHA_IDLE)),
            alpha_hover=float(self.cfg.get("drawer_alpha_hover", DRAWER_ALPHA_HOVER)),
        )
        self._progress_visible = False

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

        # ── 🧷 서랍: 왼쪽 가장자리 핸들(마우스를 올리면 ▶ 가 나타난다) ──────
        # 서랍을 꺼 두어도 프레임은 폭 0 으로 두어, 설정에서 나중에 켜면
        # 다시 배치하지 않고 폭만 넓혀 바로 핸들을 쓸 수 있게 한다.
        edge_width = int(self.cfg.get("drawer_handle_width", DRAWER_HANDLE_WIDTH)) if self.drawer.enabled else 0
        edge = tk.Frame(root, bg=BG, width=edge_width, cursor="hand2")
        edge.pack(side="left", fill="y")
        try:
            edge.pack_propagate(False)
        except Exception:
            pass
        btn = tk.Button(
            edge, text="▶", command=self._drawer_collapse, bg=PANEL_DARK, fg=MUTED,
            activebackground=ACCENT, activeforeground="white", relief="flat", bd=0,
            padx=0, pady=0, width=1, cursor="hand2", highlightthickness=0, font=self.font_tiny,
        )
        edge.bind("<Enter>", self._on_edge_enter, add="+")
        edge.bind("<Leave>", self._on_edge_leave, add="+")
        # 핸들 아무 곳이나 눌러도 접을 수 있게 (▶ 가 아직 덜 렌더링됐을 때도 동작)
        edge.bind("<Button-1>", lambda e: self._drawer_collapse(), add="+")
        btn.bind("<Enter>", lambda e: btn.configure(fg=FG), add="+")
        btn.bind("<Leave>", self._on_edge_leave, add="+")
        self.edge = edge
        self.edge_btn = btn
        self._edge_btn_shown = False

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
        # 우분투 창틀의 리사이즈 경계와 헷갈리지 않게, ✕ 옆에도 '서랍으로 접기' 버튼을 둔다.
        # 왼쪽 가장자리 핸들을 찾지 않아도 언제든 한 번에 접을 수 있다.
        self.collapse_btn = small_btn(top, "▶", self._drawer_collapse, width=1)
        if not self.drawer.enabled:
            self.collapse_btn.configure(state="disabled", fg=MUTED)
        self.collapse_btn.pack(side="right", padx=(0, 2))
        self.new_btn = small_btn(top, "＋", self._on_new_chat, width=1)
        self.new_btn.pack(side="right")
        self.settings_btn = small_btn(top, "⚙", self._open_settings, width=1)
        self.settings_btn.pack(side="right")

        self.top_var = tk.BooleanVar(value=bool(self.cfg.get("always_on_top", True)))
        self.top_check = tk.Checkbutton(
            top, text=tr("top.always_on_top"), variable=self.top_var, command=self._toggle_topmost,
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
        self.version_label = tk.Label(
            bar, text=tr("version.short", version=APP_VERSION), bg=PANEL_DARK, fg=MUTED,
            font=self.font_tiny,
        )
        self.version_label.pack(side="right", padx=8)

        # ── 입력 영역(첨부 칩 + 입력창 + 버튼) ─────────────────────────────
        composer = tk.Frame(root, bg=PANEL)
        composer.pack(side="bottom", fill="x")
        self.composer = composer

        self.chips = tk.Frame(composer, bg=PANEL)
        # 모델을 불러오는 동안만 보이는 얇은 진행률 게이지(첫 토큰 전)
        self.progress_frame = tk.Frame(composer, bg=PANEL_DARK, height=3)
        self.progress_fill = tk.Frame(self.progress_frame, bg=ACCENT, height=3)
        try:
            self.progress_fill.place(x=0, y=0, relwidth=0, relheight=1)
        except Exception:
            pass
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
            row, text=tr("status.idle"), bg=PANEL, fg=MUTED, font=self.font_small, anchor="w"
        )
        self.status_label.pack(side="left", padx=(4, 0))

        self.send_btn = tk.Button(
            row, text=tr("button.send"), command=self._on_send, bg=ACCENT, fg="white",
            activebackground="#2f6ae0", activeforeground="white", relief="flat", bd=0,
            padx=10, cursor="hand2", highlightthickness=0, font=self.font_small,
        )
        self.send_btn.pack(side="right")
        self.stop_btn = tk.Button(
            row, text=tr("button.stop"), command=self._on_stop, bg="#3a3f47", fg=FG,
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
            spacing1=1, spacing3=3, state="disabled", cursor="xterm",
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
        # 말풍선 본문 — 드래그로 원하는 부분만 선택하고 Ctrl+C / 우클릭으로 복사 (1.2.3)
        #   비활성(state=disabled) Text 도 선택과 포커스는 받지만, 클래스 바인딩이 아닌
        #   위젯 바인딩으로 직접 잡아 두면 초점이 어디로 가 있든 확실히 동작한다.
        for sequence in ("<Control-c>", "<Control-C>"):
            self.chat.bind(sequence, self._copy_chat_selection, add="+")
        self.chat.bind("<Configure>", self._sync_copy_rows, add="+")
        self.menu.add_command(label=tr("menu.copy_selection"), command=self._copy_selection)
        self.menu.add_command(label=tr("menu.copy_all"), command=self._copy_all)
        self.menu.add_separator()
        self.menu.add_command(label=tr("menu.new_chat"), command=self._on_new_chat)
        self.chat.bind("<Button-3>", self._show_menu)

        # 창 이동(제목표시줄 없음)
        for widget in (top, self.model_label):
            widget.bind("<Button-1>", self._start_move)
            widget.bind("<B1-Motion>", self._on_move)

        # 아이콘만 있는 버튼의 툴팁(현재 언어로 표시)
        self._tooltips = [
            _Tooltip(self.close_btn, "tip.close", self.font_tiny),
            _Tooltip(self.new_btn, "tip.new_chat", self.font_tiny),
            _Tooltip(self.settings_btn, "tip.settings", self.font_tiny),
            _Tooltip(self.gui_check, "tip.gui", self.font_tiny),
            _Tooltip(self.attach_btn, "tip.attach", self.font_tiny),
            _Tooltip(self.shot_btn, "tip.screenshot", self.font_tiny),
            _Tooltip(self.model_btn, "tip.model_menu", self.font_tiny),
            _Tooltip(self.edge, "tip.collapse_drawer", self.font_tiny),
            _Tooltip(self.collapse_btn, "tip.collapse_drawer", self.font_tiny),
        ]
        # 툴팁이 창에 남지 않게: 포커스를 잃거나 · 창이 접히거나 · 아무 곳이나 누르면 모두 지운다
        self._bind_tooltip_dismiss()

        self._render_chips()

    def _bind_tooltip_dismiss(self):
        """툴팁이 바탕화면에 남는 현상(1.2.2 이전) 방지 — 전역 이벤트에서 한 번에 지운다."""
        for sequence in ("<FocusOut>", "<Unmap>", "<Destroy>", "<ButtonPress>"):
            try:
                self.root.bind(sequence, lambda event: _Tooltip.hide_all(), add="+")
            except Exception:
                pass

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
        self.root.geometry(drawer_panel_geometry(sw, sh, width))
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
        self._append(tr("welcome.title"), "note")
        self._append(tr("welcome.body"), "note")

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
            self._set_status(tr("status.idle"))

    # --- 🧷 서랍(자동 숨김) — DrawerController 가 부르는 화면 조작 ----------
    @property
    def alpha_supported(self) -> bool:
        """반투명(-alpha) 지원 여부. 창이 뜬 뒤 처음 필요할 때 한 번만 시험한다."""
        if self._alpha_supported is None:
            self._alpha_supported = self._probe_alpha()
        return self._alpha_supported

    def _probe_alpha(self) -> bool:
        """-alpha(반투명)를 실제로 쓸 수 있는지 한 번만 시험한다. 실패하면 조용히 포기."""
        try:
            self.root.attributes("-alpha", 0.9)
            value = float(self.root.attributes("-alpha"))
            return abs(value - 0.9) < 0.06
        except Exception:
            return False
        finally:
            try:
                self.root.attributes("-alpha", 1.0)
            except Exception:
                pass

    def _edge_btn_visible(self) -> bool:
        """▶ 버튼이 지금 화면에 배치되어 있는지.

        실제 tkinter 위젯에는 fake_tk 의 `.packed` 같은 속성이 없다(1.2.0 의
        AttributeError 원인). 명시적 플래그를 정본으로 두고, 배치 관리자 상태
        (winfo_manager())로 한 번 더 확인해 창 관리자/재배치 상황에서도 맞게 동작한다.
        """
        if self.edge_btn is None:
            return False
        if self._edge_btn_shown:
            return True
        try:
            return bool(self.edge_btn.winfo_manager())
        except Exception:
            return False

    def _on_edge_enter(self, event=None):
        """창 왼쪽 가장자리에 마우스가 오면 ▶ 를 보여준다."""
        if self.edge_btn is None or self.drawer.collapsed or not self.drawer.enabled:
            return None
        try:
            height = int(self.root.winfo_height() or 1080)
        except Exception:
            height = 1080
        try:
            if not self._edge_btn_visible():
                self.edge_btn.pack(side="top", fill="x", pady=(max(24, height // 2 - 20), 0))
                self._edge_btn_shown = True
            self.edge_btn.configure(fg=FG)
            self.edge_btn.lift()
        except Exception:
            self._edge_btn_shown = False
        try:
            self.edge.configure(bg=PANEL)  # 핸들 영역을 살짝 밝혀 잡기 쉽게
        except Exception:
            pass
        return None

    def _on_edge_leave(self, event=None):
        """핸들에서 벗어나면 ▶ 를 숨긴다.

        포인터가 ▶ 버튼(자식)으로 들어간 경우(Tk 의 NotifyInferior)에는 숨기지 않는다 —
        그렇지 않으면 버튼이 사라져 누를 수 없다.
        """
        if self.edge_btn is None:
            return None
        if str(getattr(event, "detail", "") or "") == "NotifyInferior":
            return None
        try:
            self.edge_btn.pack_forget()
            self._edge_btn_shown = False
            self.edge_btn.configure(fg=MUTED)
        except Exception:
            pass
        try:
            if self.edge is not None:
                self.edge.configure(bg=BG)
        except Exception:
            pass
        return None

    def _drawer_collapse(self):
        _Tooltip.hide_all()  # 접히는 순간 뜬 툴팁을 남기지 않는다
        return self.drawer.collapse()

    def _drawer_expand(self):
        return self.drawer.click_tab()

    # DrawerController view 인터페이스
    def drawer_hide_panel(self):
        # 창을 접기 전에 툴팁을 모두 지운다(바탕화면에 남지 않게)
        _Tooltip.hide_all()
        try:
            self.root.withdraw()
        except Exception:
            pass

    def drawer_show_panel(self):
        try:
            self.root.deiconify()
        except Exception:
            pass
        try:
            width = int(self.cfg.get("width") or 380)
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            self.root.geometry(drawer_panel_geometry(sw, sh, width))
        except Exception:
            pass
        self._apply_topmost()
        try:
            self.root.lift()
        except Exception:
            pass

    def drawer_show_tab(self):
        """화면 오른쪽 끝의 얇은 서랍 탭(◀)을 만든다/보인다.

        실제 tkinter.Toplevel 에서 `overrideredirect(True)` · `-topmost` · `-alpha` 는
        창 관리자/컴포지터에 따라 예외를 내거나 조용히 무시한다. 하나가 실패해도 탭은
        반드시 뜨도록 각 옵션을 따로 감싸고, 창은 먼저 숨긴 채로 만든 뒤 마지막에 보인다
        (보이기 전 옵션 변경은 X11 에서 깜빡임·경계 깨짐을 만든다).
        """
        if self.tab_window is None:
            try:
                win = tk.Toplevel(self.root)
                try:
                    win.withdraw()  # 옵션을 다 잡은 뒤에 보인다
                except Exception:
                    pass
                try:
                    win.overrideredirect(True)
                except Exception:
                    pass
                win.configure(bg=PANEL_DARK)
                label = tk.Label(
                    win, text="◀", bg=PANEL_DARK, fg=MUTED, font=self.font_small,
                    cursor="hand2", bd=0, padx=0, pady=0,
                )
                label.pack(fill="both", expand=True)
                for seq, handler in (("<Button-1>", lambda e: self._drawer_expand()),
                                     ("<Enter>", lambda e: self.drawer.hover_tab(True)),
                                     ("<Leave>", self._on_tab_leave)):
                    try:
                        label.bind(seq, handler, add="+")
                        win.bind(seq, handler, add="+")
                    except Exception:
                        pass
                self.tab_window = win
                self.tab_label = label
                # 두 툴팁(탭 라벨·탭 창)은 반드시 보관한다 — 사라지면 hide_all 로 지울 수 없다
                self.tab_tips = [_Tooltip(label, "tip.expand_drawer", self.font_tiny)]
                self.tab_tip = _Tooltip(win, "tip.expand_drawer", self.font_tiny)
                self.tab_tips.append(self.tab_tip)
            except Exception:
                self.tab_window = None
                self.tab_label = None
                return
        # 탭을 띄우기 전에 남아 있던 툴팁을 지우고, 탭 포커스로 인한 잔상도 없앤다
        _Tooltip.hide_all()
        try:
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            self.tab_window.geometry(drawer_tab_geometry(sw, sh, self.drawer.tab_width))
        except Exception:
            pass
        try:
            self.tab_window.attributes("-topmost", True)
        except Exception:
            pass
        try:
            self.tab_window.deiconify()
        except Exception:
            pass
        # deiconify 뒤에는 일부 창 관리자가 -topmost 를 되돌린다 → 한 번 더 올린다
        try:
            self.tab_window.attributes("-topmost", True)
            self.tab_window.lift()
        except Exception:
            pass
        self.drawer_set_tab_hover(False)

    def drawer_hide_tab(self):
        if self.tab_window is None:
            return
        try:
            self.tab_window.withdraw()
        except Exception:
            pass

    def _on_tab_leave(self, event=None):
        """탭에서 벗어났을 때만 흐리게. 포인터가 안쪽 라벨로 옴기는 경우는 무시."""
        if str(getattr(event, "detail", "") or "") == "NotifyInferior":
            return None
        return self.drawer.hover_tab(False)

    def _set_tab_alpha(self, value: float) -> bool:
        """탭 창에 -alpha 를 적용하고 실제로 먹혔는지 확인한다(미지원이면 False)."""
        if self.tab_window is None:
            return False
        value = min(1.0, max(0.05, float(value)))
        try:
            self.tab_window.attributes("-alpha", value)
            got = float(self.tab_window.attributes("-alpha"))
        except Exception:
            return False
        return abs(got - value) < 0.06

    def drawer_set_tab_alpha(self, alpha):
        """alpha=None 이면 -alpha 미지원 환경 → 어두운 불투명 폴백 스타일."""
        if self.tab_window is None:
            return
        if alpha is None:
            self._tab_alpha_ok = False
            self._set_tab_alpha(1.0)
            try:
                self.tab_label.configure(bg=PANEL_DARK, fg=FG)
                self.tab_window.configure(bg=PANEL_DARK)
            except Exception:
                pass
            return
        self._tab_alpha_ok = self._set_tab_alpha(float(alpha))
        if not self._tab_alpha_ok:
            # -alpha 가 무시되는 컴포지터: 투명 대신 또렷한 불투명 탭으로 대체
            try:
                self.tab_label.configure(bg=PANEL_DARK, fg=FG)
                self.tab_window.configure(bg=PANEL_DARK)
            except Exception:
                pass

    def drawer_set_tab_hover(self, hovering: bool):
        if self.tab_window is None:
            return
        # 루트 창이 아니라 '탭 창'이 -alpha 를 실제로 받았는지로 색을 정한다(폴백이면 밝게)
        alpha_ok = self.alpha_supported if self._tab_alpha_ok is None else self._tab_alpha_ok
        try:
            self.tab_label.configure(fg=ACCENT if hovering else (FG if not alpha_ok else MUTED))
        except Exception:
            pass

    def drawer_focus_input(self):
        """서랍에서 펼칠 때 입력창 포커스를 되살린다(바로 타자칠 수 있게)."""
        self._focus_input()
        try:
            self.root.after(60, self._focus_input)
        except Exception:
            pass

    def drawer_note(self, key: str, **fmt):
        try:
            self._append("\n" + tr(key, **fmt) + "\n", "note")
        except Exception:
            pass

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
        """바 안 아무 곳이나 클릭 → 창 포커스를 잡고 입력창에 커서를 둔다(클릭 후 바로 타이핑).

        명령어 블록·채팅 본문을 누를 때는 입력창으로 포커스를 옮기지 않는다
        (옮기면 드래그 선택 뒤 Ctrl+C 가 엉뚱한 곳으로 가서 복사가 안 된다).
        """
        widget = getattr(event, "widget", None)
        if getattr(widget, "is_command_block", False):
            return None  # 블록이 자체 클릭 처리에서 자신에게 포커스를 준다
        if getattr(widget, "is_copy_button", False):
            return None  # 복사 아이콘은 누른 일만 하고 입력창 초점을 가져가지 않는다
        if widget is getattr(self, "chat", None):
            try:
                self.root.focus_force()
            except Exception:
                pass
            try:
                self.chat.focus_force()
            except Exception:
                pass
            return None
        self._force_focus(self.input)
        return None

    def _update_model_labels(self):
        provider = self.cfg.get("provider") or "ollama"
        model = active_model(self.cfg)
        short = model if len(model) <= 26 else model[:25] + "…"
        try:
            self.model_label.configure(text=(short or tr("model.none_hint")))
            self.bottom_label.configure(text=f"🤖 {provider} · {short or tr('model.none_short')}")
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

    def _copy_chat_selection(self, event=None):
        """채팅 본문에서 드래그로 고른 부분만 클립보드로 (Ctrl+C)."""
        try:
            text = self.chat.get("sel.first", "sel.last")
        except Exception:
            return None
        if text:
            self._clipboard(text)
            self._set_status(tr("note.copied"), OK_FG)
        return "break"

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

    # --- sudo 암호 (작업 스레드 ↔ 메인 스레드) ---------------------------
    def _ask_sudo_password(self, command: str = ""):
        """sudo 가 암호를 기다릴 때 ShellRunner(작업 스레드)가 부른다.

        암호 창은 메인 스레드에서만 만들 수 있으므로 이벤트 큐에 요청을 넣고 기다린다.
        암호는 메모리에만 두고(파일·설정 저장 안 함) 5분 동안 재사용한다.
        """
        now = time.monotonic()
        if self._sudo_password and (now - self._sudo_password_time) < SUDO_PASSWORD_TTL:
            return self._sudo_password
        if threading.current_thread() is threading.main_thread():
            return None   # 메인 스레드에서는 창을 띄우고 기다릴 수 없다(작업 스레드 전용)
        box = {"value": None}
        done = threading.Event()
        self._sudo_wait = (box, done)
        try:
            self.events.put({"type": "sudo_ask", "command": command})
        except Exception:
            return None
        if not done.wait(SUDO_PROMPT_TIMEOUT):
            return None
        value = box.get("value") or None
        if value:
            self._sudo_password = value
            self._sudo_password_time = time.monotonic()
        else:
            try:
                self.events.put({"type": "note", "text": tr("note.sudo_cancelled")})
            except Exception:
                pass
        return value

    def _show_sudo_dialog(self, command: str = ""):
        """관리자(sudo) 암호 입력 창 — 이 결과를 실행 중인 작업 스레드가 기다린다."""
        wait = getattr(self, "_sudo_wait", None)
        if not wait:
            return
        box, done = wait
        state = {"sent": False}
        try:
            win = tk.Toplevel(self.root)
            win.title(tr("sudo.title"))
            win.configure(bg=BG)
            try:
                win.attributes("-topmost", True)
            except Exception:
                pass
            try:
                sw = int(self.root.winfo_screenwidth())
                sh = int(self.root.winfo_screenheight())
                win.geometry(f"380x200+{max(0, sw // 2 - 190)}+{max(0, sh // 2 - 100)}")
            except Exception:
                pass
            tk.Label(
                win, text=tr("sudo.prompt", command=_short_text(command, 90)),
                bg=BG, fg=FG, font=self.font_small, justify="left", anchor="w", wraplength=340,
            ).pack(fill="x", padx=12, pady=(12, 8))
            self._sudo_entry_var = tk.StringVar(value="")
            entry = tk.Entry(
                win, textvariable=self._sudo_entry_var, show="•", bg=INPUT_BG, fg=FG,
                insertbackground=FG, bd=0, highlightthickness=1,
                highlightbackground="#3a3f47", font=self.font_ui,
            )
            entry.pack(fill="x", padx=12, pady=(0, 6))
            tk.Label(
                win, text=tr("sudo.hint"), bg=BG, fg=MUTED, font=self.font_tiny,
                justify="left", anchor="w", wraplength=340,
            ).pack(fill="x", padx=12)
            row = tk.Frame(win, bg=BG)
            row.pack(fill="x", padx=12, pady=(8, 10))

            def finish(value):
                if state["sent"]:
                    return
                state["sent"] = True
                text = "" if value is None else str(value).strip()
                box["value"] = text or None
                self._sudo_dialog = None
                self._sudo_cancel = None
                self._sudo_entry_var = None
                try:
                    win.destroy()
                except Exception:
                    pass
                done.set()

            def submit(event=None):
                value = ""
                try:
                    value = self._sudo_entry_var.get() if self._sudo_entry_var else ""
                except Exception:
                    value = ""
                finish(value)
                return "break"

            tk.Button(
                row, text=tr("sudo.cancel"), command=lambda: finish(None), bg="#3a3f47", fg=FG,
                activebackground="#4a505a", activeforeground=FG, relief="flat", bd=0,
                padx=10, cursor="hand2", highlightthickness=0, font=self.font_small,
            ).pack(side="right", padx=(0, 6))
            tk.Button(
                row, text=tr("sudo.ok"), command=submit, bg=ACCENT, fg="white",
                activebackground="#2f6ae0", activeforeground="white", relief="flat", bd=0,
                padx=12, cursor="hand2", highlightthickness=0, font=self.font_small,
            ).pack(side="right")
            for sequence, handler in (("<Return>", submit), ("<Escape>", lambda e: finish(None))):
                try:
                    entry.bind(sequence, handler, add="+")
                except Exception:
                    pass
            try:
                win.protocol("WM_DELETE_WINDOW", lambda: finish(None))
            except Exception:
                pass
            self._sudo_dialog = win
            self._sudo_cancel = lambda: finish(None)
            self._append("\n" + tr("note.sudo_prompt") + "\n", "note")
            try:
                win.focus_force()
            except Exception:
                pass
            try:
                entry.focus_set()
            except Exception:
                pass
        except Exception as exc:
            self._append("\n" + tr("note.sudo_window_failed", error=exc) + "\n", "err")
            try:
                done.set()
            except Exception:
                pass

    def _on_close(self):
        self._sudo_password = None  # 메모리에 둔 암호도 함께 버린다
        if self._sudo_cancel is not None:
            try:
                self._sudo_cancel()
            except Exception:
                pass
        _Tooltip.hide_all()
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
        self._append(tr("note.models_loading") + "\n", "note")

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
                self._append(tr("note.no_ollama_models") + "\n", "note")
            else:
                self._append(tr("note.no_models_provider", provider=provider) + "\n", "note")
            return
        if auto_pick and not active_model(self.cfg):
            self._set_model(self.model_cache[0], announce=False)
            self._append(tr("note.model_auto", model=self.model_cache[0]) + "\n", "note")

    def _set_model(self, name: str, announce: bool = True):
        name = (name or "").strip()
        if not name:
            return
        set_active_model(self.cfg, name)
        self.session.model = name
        self._update_model_labels()
        save_config(self.cfg)
        if announce:
            self._append("\n" + tr("note.model_changed", provider=self.cfg.get("provider"), model=name) + "\n", "note")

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
            self._append("\n" + tr("note.provider_changed", provider=provider_label(provider)) + "\n", "note")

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
        self._set_status(tr("status.loading_models"))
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
            menu.add_command(label=mark + provider_label(provider),
                             command=lambda p=provider: self._set_provider(p))
        menu.add_separator()
        current = active_model(self.cfg)
        if not names:
            menu.add_command(label=tr("menu.no_models", provider=current_provider), state="disabled")
        else:
            for name in names:
                mark = "● " if name == current else "   "
                menu.add_command(label=mark + name, command=lambda n=name: self._set_model(n))
        menu.add_separator()
        menu.add_command(label=tr("menu.settings"), command=self._open_settings)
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
            self._append("\n" + tr("note.gui_off") + "\n", "note")
            return
        lines = [tr("note.gui_on")]
        status = gui_tool_status()
        if not status["capture"]:
            lines.append(tr("note.gui_capture_missing", hint=capture_install_hint()))
        else:
            lines.append(tr("note.gui_capture_tools", tools=", ".join(status["capture"])))
        missing = [name for name in GUI_TOOLS if not status.get(name)]
        if missing:
            lines.append(tr("note.gui_tools_missing", tools=", ".join(missing), hint=gui_tools_install_hint()))
        if looks_like_vision_model(self.session.model) is False:
            lines.append(tr("note.gui_text_model", model=self.session.model))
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
            self._append("\n" + tr("note.attach_max", count=MAX_ATTACHMENTS) + "\n", "note")
            return
        try:
            path = filedialog.askopenfilename(
                title=tr("attach.title"),
                filetypes=[
                    (tr("attach.images"), "*.png *.jpg *.jpeg *.webp *.gif"),
                    (tr("attach.texts"), "*.txt *.md *.py *.sh *.json *.yaml *.yml *.toml *.ini *.conf *.cfg *.log *.csv *.c *.h *.cpp *.js *.ts *.html *.css"),
                    (tr("attach.all"), "*"),
                ],
            )
        except Exception as exc:
            self._append("\n" + tr("note.file_dialog_failed", error=exc) + "\n", "note")
            return
        if not path:
            return
        try:
            att = load_attachment(path, int(self.cfg.get("max_attach_chars", 2000)))
        except Exception as exc:
            self._append("\n" + tr("note.attach_failed", error=exc) + "\n", "err")
            return
        if any(a.get("path") == att.get("path") for a in self.attachments):
            self._append("\n" + tr("note.attach_duplicate") + "\n", "note")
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
            self._append("\n" + tr("note.attach_max", count=MAX_ATTACHMENTS) + "\n", "note")
            return
        self._set_status(tr("status.capture_pending"))
        shot = self.capture.capture()
        if not shot.get("ok"):
            self._append("\n" + tr("note.capture_failed", error=shot.get("error")) + "\n"
                        + (shot.get("hint") or capture_install_hint()) + "\n", "err")
            self._set_status(tr("status.idle"))
            return
        try:
            att = load_attachment(shot["path"], int(self.cfg.get("max_attach_chars", 2000)))
        except Exception as exc:
            self._append("\n" + tr("note.attach_failed", error=exc) + "\n", "err")
            self._set_status(tr("status.idle"))
            return
        if any(a.get("path") == att.get("path") for a in self.attachments):
            self._append("\n" + tr("note.screen_duplicate") + "\n", "note")
            self._set_status(tr("status.idle"))
            return
        self.attachments.append(att)
        self._render_chips()
        self._set_status(tr("status.captured"))
        self._append("\n" + tr("note.screen_attached", tool=shot.get("tool"),
                                 size=human_size(shot.get("bytes", 0))) + "\n", "note")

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
        if self._sudo_cancel is not None:
            self._sudo_cancel()   # 암호 창을 기다리는 중이면 먼저 닫는다
        if not self.busy:
            return
        self.cancel.set()
        self._append("\n" + tr("note.cancel_request") + "\n", "note")

    def _start(self, factory):
        if self.busy:
            return
        self.cancel = threading.Event()
        self._set_busy(True)
        self._set_status(tr("status.generating"))
        cancel = self.cancel

        def run():
            try:
                for event in factory(cancel):
                    self.events.put(event)
            except Exception as exc:
                self.events.put({"type": "error",
                                 "text": tr("error.internal", error=f"{type(exc).__name__}: {exc}")})
            finally:
                self.events.put({"type": "idle"})

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def _run_manual(self, command: str):
        if self.busy:
            self._append("\n" + tr("note.busy") + "\n", "note")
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
                    self._append("\n" + tr("note.render_error", error=exc) + "\n", "note")
        except queue.Empty:
            pass
        try:
            self.root.after(40, self._poll)
        except Exception:
            pass

    def _handle(self, event):
        kind = event.get("type")
        if kind == "user":
            self._finish_answer()   # 이전 답변이 아직 열려 있으면 복사 아이콘부터 달아 둔다
            self._ai_open = False
            self._hide_progress()
            self._append(f"\n{event.get('text', '')}\n", "user")
        elif kind == "progress":
            self._show_progress(int(event.get("percent") or 0), event.get("text") or "",
                                done=(event.get("stage") == "done"))
        elif kind == "delta":
            if not self._ai_open:
                self._ai_open = True
                self._answer = []
                self._append("\n", "ai")
                self._set_status(tr("status.generating"))
            self._hide_progress()
            text = event.get("text", "")
            self._answer.append(text)
            self._append(text, "ai")
        elif kind == "done":
            self._finish_answer()
            self._hide_progress()
            self._set_status(tr("status.idle"))
        elif kind == "pending":
            commands = event.get("commands") or []
            self._hide_progress()
            self._append("\n" + tr("note.pending", count=len(commands)) + "\n", "note")
            for command in commands:
                self._add_run_row(command)
            self._set_status(tr("status.idle"))
        elif kind == "exec_start":
            self._add_command_block(event.get("command", ""))
            self._set_status(tr("status.executing"))
        elif kind == "exec_done":
            self._render_result(event.get("result"))
            self._set_status(tr("status.generating"))
        elif kind == "limit":
            self._append("\n" + tr("note.limit", count=self.session.max_runs) + "\n", "note")
            for command in event.get("commands") or []:
                self._add_run_row(command)
            self._set_status(tr("status.idle"))
        elif kind == "note":
            self._hide_progress()
            self._append("\n" + str(event.get("text", "")) + "\n", "note")
            self._set_status(tr("status.idle"))
        elif kind == "screenshot_start":
            self._append("\n" + tr("note.capture_start") + "\n", "note")
            self._set_status(tr("status.capturing"))
        elif kind == "screenshot_done":
            self._append("\n" + tr("note.capture_done", tool=event.get("tool") or "capture") + "\n", "note")
            self._set_status(tr("status.generating"))
        elif kind == "screenshot_failed":
            hint = event.get("hint") or ""
            text = "\n" + tr("note.capture_failed", error=event.get("text", ""))
            if hint:
                text += "\n" + hint
            self._append(text + "\n", "err")
            self._set_status(tr("status.generating"))
        elif kind == "screenshot_limit":
            self._append("\n" + tr("note.capture_limit", count=self.session.max_screenshots) + "\n", "note")
            self._set_status(tr("status.idle"))
        elif kind == "error":
            self._finish_answer()
            self._ai_open = False
            self._hide_progress()
            self._append("\n" + tr("note.error", text=event.get("text", "")) + "\n", "err")
            self._set_status(tr("status.error"), ERR_FG)
        elif kind == "cancelled":
            self._finish_answer()
            self._ai_open = False
            self._hide_progress()
            self._append("\n" + tr("note.cancelled") + "\n", "note")
            self._set_status(tr("status.idle"))
        elif kind == "idle":
            self._finish_answer()
            self._ai_open = False
            self._hide_progress()
            self._set_busy(False)
        elif kind == "models":
            self._handle_models(event.get("names") or [], bool(event.get("auto_pick")))
        elif kind == "model_menu":
            if event.get("provider") not in (None, self.cfg.get("provider")):
                return
            self.model_cache = event.get("names") or []
            self._set_status(tr("status.idle"))
            self._show_model_menu(self.model_cache, event.get("x", 0), event.get("y", 0))
        elif kind == "sudo_ask":
            self._show_sudo_dialog(event.get("command") or "")

    # --- 모델 로드 진행률 UI ----------------------------------------------
    def _show_progress(self, percent: int, text: str = "", done: bool = False):
        """하단 상태 바에 “모델 불러오는 중… 65% (4s)” + 얇은 게이지를 보여준다."""
        try:
            percent = max(0, min(100, int(percent)))
        except (TypeError, ValueError):
            percent = 0
        if text:
            self._set_status(text, ACCENT if not done else OK_FG)
        if not self._progress_visible:
            try:
                self.progress_frame.pack(side="bottom", fill="x")
            except Exception:
                pass
            self._progress_visible = True
        try:
            self.progress_fill.place(x=0, y=0, relwidth=percent / 100.0, relheight=1)
            self.progress_fill.configure(bg=ACCENT if not done else OK_FG)
        except Exception:
            pass
        if done:
            try:
                self.root.after(500, self._hide_progress)
            except Exception:
                pass

    def _hide_progress(self):
        if not getattr(self, "_progress_visible", False):
            return
        self._progress_visible = False
        try:
            self.progress_frame.pack_forget()
        except Exception:
            pass

    def _render_result(self, result: CommandResult):
        if result is None:
            return
        self._append(status_line(result.exit_code, result.timed_out, result.duration) + "\n", "note")
        out = (result.stdout or "").rstrip()
        err = (result.stderr or "").rstrip()
        if out:
            self._append(truncate_output(out, MAX_OUTPUT_CHARS) + "\n", "out")
        if err:
            self._append(truncate_output(err, MAX_OUTPUT_CHARS) + "\n", "err")
        if not out and not err:
            self._append(tr("note.no_output") + "\n", "note")

    def _add_run_row(self, command: str):
        """자동 실행이 꺼져 있을 때: 명령어 블록 + ▶ 실행 버튼 한 줄."""
        frame = tk.Frame(self.chat, bg=BG)
        block = command_block_class()(
            frame, command, font=self.font_mono_sm, width_chars=self._command_chars(offset=90),
            bg=CMD_BG,
        )
        block.pack(side="left", fill="x", expand=True, padx=(0, 4), pady=2)
        tk.Button(
            frame, text=tr("button.run"), command=lambda c=command: self._run_manual(c),
            bg="#3a3f47", fg=FG, activebackground=ACCENT, activeforeground="white",
            relief="flat", bd=0, padx=6, cursor="hand2", highlightthickness=0,
            font=self.font_small,
        ).pack(side="right", padx=(0, 4), pady=2)
        self._command_blocks.append(block)
        self._embed(self.chat, frame)

    def _add_command_block(self, command: str):
        """실행한 명령어를 드래그 선택·복사할 수 있는 읽기 전용 블록으로 보여 준다."""
        block = command_block_class()(self.chat, command, font=self.font_mono_sm,
                             width_chars=self._command_chars())
        self._command_blocks.append(block)
        self._embed(self.chat, block)
        return block

    def _embed(self, text_widget, widget):
        """채팅창에 위젯 한 개를 넣고 줄바꿈을 보충한다."""
        try:
            text_widget.configure(state="normal")
            text_widget.insert("end", "\n")
            text_widget.window_create("end", window=widget, padx=8, pady=2)
            text_widget.insert("end", "\n")
            text_widget.configure(state="disabled")
            text_widget.see("end")
        except Exception as exc:
            self._append("\n" + tr("note.render_error", error=exc) + "\n", "note")

    # --- 답변 복사 아이콘 (1.2.3) -----------------------------------------
    def _finish_answer(self):
        """스트리밍이 끝난 답변을 마무리하고, 그 아래에 복사 아이콘을 붙인다.

        복사할 글자는 화면에 그려진 것이 아니라 **모델이 보낸 답변(text) 그대로**를
        모아 둔 `self._answer` 이다 — 명령 실행 안내·결과가 사이에 끼어도 답변만 깔끔하게 복사된다.
        """
        text = "".join(self._answer).strip("\n")
        self._answer = []
        if self._ai_open:
            self._append("\n", ())
            self._ai_open = False
        if not text.strip():
            return None
        return self._add_copy_row(text)

    def _add_copy_row(self, text: str):
        """답변 한 개 아래 오른쪽에 단색 복사 표현 아이콘을 붙인다(누르면 그 답변 전체)."""
        try:
            row = tk.Frame(self.chat, bg=BG, width=self._copy_row_width(), height=COPY_ROW_HEIGHT)
            row.pack_propagate(False)
            button = copy_button_class()(row, text=text, bg=BG, on_copy=self._after_answer_copied)
            button.pack(side="right", padx=(0, 8))
            _Tooltip(button, "tip.copy_answer", self.font_tiny)
            # 창(window) 아이템은 한 글자처럼 놓이므로, 빈 줄의 끝에 넣어 오른쪽 정렬된 줄을 만든다
            self.chat.configure(state="normal")
            self.chat.window_create("end", window=row, padx=0, pady=0)
            self.chat.insert("end", "\n")
            self.chat.configure(state="disabled")
            self.chat.see("end")
            self._copy_rows.append((row, button))
            return button
        except Exception as exc:
            self._append("\n" + tr("note.render_error", error=exc) + "\n", "note")
            return None

    def _copy_row_width(self) -> int:
        try:
            return max(60, int(self.chat.winfo_width() or 0) - 18)
        except Exception:
            return 60

    def _sync_copy_rows(self, event=None):
        """채팅창 폭이 바뀌면 복사 아이콘 줄의 폭을 함께 맞춘다(오른쪽 정렬 유지)."""
        if not self._copy_rows:
            return None
        width = self._copy_row_width()
        for row, _button in list(self._copy_rows):
            try:
                row.configure(width=width)
            except Exception:
                pass
        return None

    def _after_answer_copied(self, text: str = ""):
        """복사 아이콘을 누른 직후 — 상태 바에 ‘복사됨’을 잠깐 보여 준다."""
        if self.busy:
            return None
        self._set_status(tr("note.copied"), OK_FG)
        try:
            self.root.after(1500, lambda: self._set_status(tr("status.idle")))
        except Exception:
            pass
        return None

    def answer_copy_texts(self) -> list[str]:
        """화면에 올라 있는 답변 복사 아이콘들의 글자 — 테스트·확인용."""
        return [button.text_content() for _row, button in list(self._copy_rows)]

    def _command_chars(self, offset: int = 40) -> int:
        """채팅창 폭에 맞춘 명령어 블록의 글자 수(고정폭 8pt ≈ 7.2px/자)."""
        try:
            width = int(self.chat.winfo_width() or 0)
        except Exception:
            width = 0
        if width <= 1:
            try:
                width = int(self.cfg.get("width") or 380)
            except Exception:
                width = 380
        return max(16, int((width - offset) / 7.2))

    def command_texts(self) -> list[str]:
        """화면에 올라 있는 명령어 블록들의 글자(`$ 명령`) — 테스트·복사 확인용."""
        return [block.text_content() for block in list(self._command_blocks)]

    # --- 새 대화 / 설정 --------------------------------------------------
    def _on_new_chat(self):
        self.session.reset()
        self._ai_open = False
        self._answer = []
        try:
            self.chat.configure(state="normal")
            self.chat.delete("1.0", "end")
            self.chat.configure(state="disabled")
        except Exception:
            pass
        self.attachments = []
        self._render_chips()
        self._command_blocks = []
        self._copy_rows = []
        self._welcome()

    def _open_settings(self):
        try:
            SettingsDialog(self)
        except Exception as exc:
            self._append("\n" + tr("note.settings_failed", error=exc) + "\n", "err")

    def apply_config(self):
        self.cfg = normalize_config(self.cfg)
        previous_language = get_language()
        new_language = set_language(self.cfg.get("language"))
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
        self.session.warmup_load_seconds = float(self.cfg.get("warmup_load_seconds", 3.0))
        self.session.warmup_ready_seconds = float(self.cfg.get("warmup_ready_seconds", 0.8))
        self._apply_topmost()
        self._refresh_gui_controls()
        self._update_model_labels()
        self._apply_drawer_settings()
        self.model_cache = []
        if new_language != previous_language:
            self._retranslate()
            self._append("\n" + tr("note.language_changed", language=language_label(new_language)) + "\n", "note")
        save_config(self.cfg)

    def _apply_drawer_settings(self):
        """설정에서 서랍/투명도/폭을 바꿨을 때 컨트롤러에 반영한다."""
        try:
            self.drawer.tab_width = max(8, int(self.cfg.get("drawer_tab_width", DRAWER_TAB_WIDTH)))
            self.drawer.alpha_idle = float(self.cfg.get("drawer_alpha_idle", DRAWER_ALPHA_IDLE))
            self.drawer.alpha_hover = float(self.cfg.get("drawer_alpha_hover", DRAWER_ALPHA_HOVER))
            self.drawer.set_enabled(bool(self.cfg.get("drawer")))
            if self.edge is not None:
                width = int(self.cfg.get("drawer_handle_width", DRAWER_HANDLE_WIDTH)) \
                    if self.drawer.enabled else 0
                self.edge.configure(width=width, bg=BG)
                if not self.drawer.enabled and self.edge_btn is not None:
                    try:
                        self.edge_btn.pack_forget()
                        self._edge_btn_shown = False
                    except Exception:
                        pass
            # 상단 바의 ▶ 도 서랍이 꺼지면 함께 비활성
            if self.collapse_btn is not None:
                self.collapse_btn.configure(
                    state="normal" if self.drawer.enabled else "disabled",
                    fg=FG if self.drawer.enabled else MUTED,
                )
        except Exception:
            pass

    def _retranslate(self):
        """언어를 바꿨을 때 지금 떠 있는 위젯 글자를 다시 쓴다(재시작 없음)."""
        _Tooltip.hide_all()  # 이전 언어의 툴팁이 남지 않게
        try:
            self.root.title(tr("app.title"))
        except Exception:
            pass
        for widget, key in ((getattr(self, "top_check", None), "top.always_on_top"),
                            (getattr(self, "send_btn", None), "button.send"),
                            (getattr(self, "stop_btn", None), "button.stop")):
            if widget is None:
                continue
            try:
                widget.configure(text=tr(key))
            except Exception:
                pass
        try:
            self.version_label.configure(text=tr("version.short", version=APP_VERSION))
        except Exception:
            pass
        self._update_model_labels()
        if not self.busy:
            self._set_status(tr("status.idle"))
        # 채팅창의 오른클릭 메뉴는 열 때마다 만들지 않고 여기서 다시 구성한다
        try:
            last = self.menu.index("end")
        except Exception:
            last = None
        if last is not None:
            try:
                self.menu.delete(0, "end")
                self.menu.add_command(label=tr("menu.copy_selection"), command=self._copy_selection)
                self.menu.add_command(label=tr("menu.copy_all"), command=self._copy_all)
                self.menu.add_separator()
                self.menu.add_command(label=tr("menu.new_chat"), command=self._on_new_chat)
            except Exception:
                pass
        try:
            self.model_btn.configure(text="▾")
        except Exception:
            pass


class SettingsDialog:
    """⚙ 설정: 공급자(ollama/openai/anthropic)별 주소·키·모델, 실행 옵션."""

    def __init__(self, app: AIBarApp):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title(tr("settings.title"))
        self.win.configure(bg=BG)
        try:
            self.win.attributes("-topmost", True)
        except Exception:
            pass
        width, height = 400, 660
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
        self.language_var = tk.StringVar(value=LANGUAGE_LABELS.get(language_from_value(cfg.get("language")),
                                                                  LANGUAGE_LABELS[DEFAULT_LANGUAGE]))
        self.provider_var = tk.StringVar(value=cfg.get("provider") or "ollama")
        self.url_var = tk.StringVar(value=str(cfg.get("ollama_url") or DEFAULT_OLLAMA_URL))
        self.openai_url_var = tk.StringVar(value=str(cfg.get("openai_base_url") or DEFAULT_OPENAI_BASE))
        self.openai_key_var = tk.StringVar(value=str(cfg.get("openai_key") or ""))
        self.anthropic_url_var = tk.StringVar(value=str(cfg.get("anthropic_base_url") or DEFAULT_ANTHROPIC_BASE))
        self.anthropic_key_var = tk.StringVar(value=str(cfg.get("anthropic_key") or ""))
        self.model_var = tk.StringVar(value=active_model(cfg))
        self.auto_var = tk.BooleanVar(value=bool(cfg.get("auto_exec")))
        self.gui_var = tk.BooleanVar(value=bool(cfg.get("gui_control")))
        self.drawer_var = tk.BooleanVar(value=bool(cfg.get("drawer", True)))
        self.top_var = tk.BooleanVar(value=bool(cfg.get("always_on_top", True)))
        self.runs_var = tk.StringVar(value=str(cfg.get("max_auto_runs", 3)))
        self.ctx_var = tk.StringVar(value=str(cfg.get("num_ctx", 2048)))
        self.predict_var = tk.StringVar(value=str(cfg.get("num_predict", 400)))
        self.show_key_var = tk.BooleanVar(value=False)

        pad = {"padx": 12}
        # --- 🌐 언어 (저장하면 재시작 없이 바로 적용) --------------------
        tk.Label(self.win, text=tr("settings.language"), bg=BG, fg=MUTED,
                 font=app.font_small).pack(anchor="w", pady=(10, 2), **pad)
        self.language_combo = ttk.Combobox(
            self.win, textvariable=self.language_var,
            values=[LANGUAGE_LABELS[code] for code in LANGUAGES],
            state="readonly", font=app.font_small,
        )
        self.language_combo.pack(fill="x", **pad)

        tk.Label(self.win, text=tr("settings.provider"), bg=BG, fg=MUTED, font=app.font_small).pack(anchor="w", pady=(8, 2), **pad)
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
            self.win, text=tr("settings.show_key"), variable=self.show_key_var, command=self._toggle_key_show,
            bg=BG, fg=MUTED, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
            highlightthickness=0, font=app.font_tiny,
        )
        self.show_key_check.pack(anchor="w", **pad)

        self.status = tk.Label(self.win, text="", bg=BG, fg=MUTED, font=app.font_small, anchor="w", wraplength=340, justify="left")
        self.status.pack(fill="x", pady=(4, 4), **pad)

        tk.Checkbutton(self.win, text=tr("settings.auto_exec"), variable=self.auto_var,
                       bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
                       highlightthickness=0, font=app.font_small).pack(anchor="w", **pad)
        self.gui_check = tk.Checkbutton(
            self.win, text=tr("settings.gui"), variable=self.gui_var,
            bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
            highlightthickness=0, font=app.font_small,
        )
        self.gui_check.pack(anchor="w", **pad)
        tools = gui_tool_status()
        capture_text = ", ".join(tools["capture"]) or tr("settings.none")
        self.gui_hint = tk.Label(
            self.win,
            text=tr("settings.gui_hint", tools=capture_text,
                    xdotool="✔" if tools["xdotool"] else "✘",
                    wmctrl="✔" if tools["wmctrl"] else "✘"),
            bg=BG, fg=MUTED, font=app.font_tiny, anchor="w", justify="left",
        )
        self.gui_hint.pack(fill="x", **pad)
        # 🧷 서랍(자동 숨김)
        self.drawer_check = tk.Checkbutton(
            self.win, text=tr("settings.drawer"), variable=self.drawer_var,
            bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG, activeforeground=FG,
            highlightthickness=0, font=app.font_small,
        )
        self.drawer_check.pack(anchor="w", **pad)
        tk.Label(self.win, text=tr("settings.drawer_hint"), bg=BG, fg=MUTED,
                 font=app.font_tiny, anchor="w", justify="left", wraplength=340).pack(fill="x", padx=12)
        tk.Checkbutton(self.win, text=tr("settings.always_on_top"), variable=self.top_var, bg=BG, fg=FG,
                       selectcolor=PANEL, activebackground=BG, activeforeground=FG,
                       highlightthickness=0, font=app.font_small).pack(anchor="w", **pad)

        row3 = tk.Frame(self.win, bg=BG)
        row3.pack(fill="x", pady=(8, 2), **pad)
        for label, var, width in ((tr("settings.max_runs"), self.runs_var, 4), ("num_ctx", self.ctx_var, 6), ("num_predict", self.predict_var, 6)):
            tk.Label(row3, text=label, bg=BG, fg=MUTED, font=app.font_tiny).pack(side="left", padx=(0, 3))
            tk.Entry(row3, textvariable=var, width=width, bg=INPUT_BG, fg=FG,
                     insertbackground=FG, relief="flat", bd=3, font=app.font_small).pack(side="left", padx=(0, 10))

        row4 = tk.Frame(self.win, bg=BG)
        row4.pack(fill="x", pady=(10, 8), **pad)
        tk.Button(row4, text=tr("button.save"), command=self.save, bg=ACCENT, fg="white", relief="flat",
                  bd=0, padx=16, cursor="hand2", highlightthickness=0,
                  activebackground="#2f6ae0", activeforeground="white",
                  font=app.font_small).pack(side="right")
        tk.Button(row4, text=tr("button.cancel"), command=self.win.destroy, bg=PANEL, fg=FG, relief="flat",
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
        tk.Label(frame, text=tr("settings.ollama_url"), bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w")
        row = tk.Frame(frame, bg=BG)
        row.pack(fill="x")
        tk.Entry(row, textvariable=self.url_var, bg=INPUT_BG, fg=FG, insertbackground=FG,
                 relief="flat", bd=4, font=self.app.font_small).pack(side="left", fill="x", expand=True)
        tk.Button(row, text=tr("button.connect"), command=self.refresh_models, bg=PANEL, fg=FG, relief="flat",
                  bd=0, padx=8, cursor="hand2", highlightthickness=0,
                  activebackground=ACCENT, activeforeground="white",
                  font=self.app.font_small).pack(side="left", padx=(4, 0))
        self._add_model_row(frame, "ollama")
        self.frames["ollama"] = frame

    def _build_openai_frame(self):
        frame = tk.Frame(self.win, bg=BG)
        tk.Label(frame, text=tr("settings.base_url_openai"), bg=BG, fg=MUTED,
                 font=self.app.font_tiny).pack(anchor="w")
        tk.Entry(frame, textvariable=self.openai_url_var, bg=INPUT_BG, fg=FG, insertbackground=FG,
                 relief="flat", bd=4, font=self.app.font_small).pack(fill="x")
        tk.Label(frame, text=tr("settings.api_key"), bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w", pady=(4, 0))
        self.openai_key_entry = tk.Entry(frame, textvariable=self.openai_key_var, show="•", bg=INPUT_BG, fg=FG,
                                         insertbackground=FG, relief="flat", bd=4, font=self.app.font_small)
        self.openai_key_entry.pack(fill="x")
        self._add_model_row(frame, "openai")
        self.frames["openai"] = frame

    def _build_anthropic_frame(self):
        frame = tk.Frame(self.win, bg=BG)
        tk.Label(frame, text=tr("settings.base_url"), bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w")
        tk.Entry(frame, textvariable=self.anthropic_url_var, bg=INPUT_BG, fg=FG, insertbackground=FG,
                 relief="flat", bd=4, font=self.app.font_small).pack(fill="x")
        tk.Label(frame, text=tr("settings.api_key"), bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w", pady=(4, 0))
        self.anthropic_key_entry = tk.Entry(frame, textvariable=self.anthropic_key_var, show="•", bg=INPUT_BG, fg=FG,
                                            insertbackground=FG, relief="flat", bd=4, font=self.app.font_small)
        self.anthropic_key_entry.pack(fill="x")
        self._add_model_row(frame, "anthropic")
        self.frames["anthropic"] = frame

    def _add_model_row(self, parent, provider):
        tk.Label(parent, text=tr("settings.model"), bg=BG, fg=MUTED, font=self.app.font_tiny).pack(anchor="w", pady=(6, 0))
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
            self.provider_hint.configure(text=provider_label(provider))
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
        self._set_status(tr("status.loading_models"))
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
            self._set_status(tr("settings.models_found", count=len(names)), OK_FG)
        else:
            msg = tr("settings.no_local_models") if provider == "ollama" else tr("settings.no_models_manual")
            self._set_status(msg, ERR_FG if provider == "ollama" else MUTED)
        return names

    def save(self):
        provider = self._current_provider()
        try:
            runs = max(1, int(str(self.runs_var.get()).strip()))
            ctx = max(512, int(str(self.ctx_var.get()).strip()))
            predict = max(64, int(str(self.predict_var.get()).strip()))
        except Exception:
            self._set_status(tr("settings.bad_number"), ERR_FG)
            return
        model = (self.model_var.get() or "").strip()
        if not model:
            self._set_status(tr("settings.enter_model"), ERR_FG)
            return
        if provider == "openai" and not (self.openai_key_var.get() or "").strip():
            self._set_status(tr("settings.need_openai_key"), ERR_FG)
            return
        if provider == "anthropic" and not (self.anthropic_key_var.get() or "").strip():
            self._set_status(tr("settings.need_anthropic_key"), ERR_FG)
            return

        cfg = self.app.cfg
        cfg.update({
            "provider": provider,
            "language": language_from_value(self.language_var.get()),
            "ollama_url": (self.url_var.get() or DEFAULT_OLLAMA_URL).strip(),
            "openai_base_url": (self.openai_url_var.get() or DEFAULT_OPENAI_BASE).strip(),
            "openai_key": (self.openai_key_var.get() or "").strip(),
            "anthropic_base_url": (self.anthropic_url_var.get() or DEFAULT_ANTHROPIC_BASE).strip(),
            "anthropic_key": (self.anthropic_key_var.get() or "").strip(),
            "auto_exec": bool(self.auto_var.get()),
            "gui_control": bool(self.gui_var.get()),
            "drawer": bool(self.drawer_var.get()),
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
    set_language(cfg.get("language"))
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
    root.title(tr("app.title"))
    AIBarApp(root, cfg)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
