#!/bin/sh
# AI Bar — 리눅스 AI 사이드바 런처
# 패키지 설치 위치: /usr/bin/ai-bar, 본체: /usr/share/ai-bar/ai_bar.py
set -e

if ! command -v python3 >/dev/null 2>&1; then
    echo "python3 가 필요합니다.  sudo apt install -y python3 python3-tk" >&2
    exit 1
fi

exec python3 /usr/share/ai-bar/ai_bar.py "$@"
