# AI Bar — 리눅스 AI 사이드바

화면 **오른쪽 세로 바**에 붙는 초경량 AI 채팅창. 대화하면서 리눅스를 직접 조작합니다.
단일 파이썬 파일 + 표준 라이브러리만 사용하고, `pip install` 은 필요 없습니다.

- **백엔드 3가지**: 로컬 `Ollama`(기본) · `OpenAI 호환`(OpenAI, Groq, OpenRouter, Gemini) · `Anthropic Claude`
- **명령 실행**: AI가 ```` ```bash ```` 블록으로 낸 명령을 실행하고 결과(stdout/stderr)를 다시 모델에 전달
- **저사양 최적화**: 시스템 프롬프트 약 130토큰, 스트리밍 표시 → i5-8250U 같은 CPU에서도 0.5B~3B 모델이 빠릿하게
- **사진·파일 첨부**: 📎 로 이미지/텍스트 파일을 붙이고 입력창 위 칩으로 확인·제거
- **화면 제어**(선택, 🖥️): 켜면 AI가 `[SCREENSHOT]` 으로 화면을 요청해 보고, `xdotool`/`wmctrl` 로 클릭·입력. 꺼 두면 프롬프트가 그대로 가벼움
- **📷 화면 캡처 버튼**: 지금 화면을 한 번 찍어 바로 첨부 (비전 모델에서 “이 화면 설명해줘”)
- **하단 모델 바**: `🤖 ollama · qwen2.5-coder:1.5b` 처럼 아주 작게 표시, `▾` 로 즉시 모델/백엔드 교체

```
┌──────────────────────────────┐
│ qwen2.5-coder:1.5b  항상위 🖥️ ⚙ ＋ ✕│
├──────────────────────────────┤
│ 🧑 디스크 용량 확인해줘         │
│                              │
│ 🤖 확인합니다.                │
│ $ df -h                      │
│ [종료코드 0 · 0.02s]          │
│ stdout:                      │
│ Filesystem  Size Used Avail  │
│ ...                          │
├──────────────────────────────┤
│ [입력창]                      │
│ 📎 📷  대기            ■중지 전송⏎│
├──────────────────────────────┤
│ 🤖 ollama · qwen2.5-coder:1.5b ▾  v1.1.1 │
└──────────────────────────────┘
```

---

## 1. 설치 (1분)

### 방법 A — deb 패키지 (권장)

```bash
sudo apt install ./ai-bar_1.1.1_all.deb
```

`python3`, `python3-tk` 는 자동으로 함께 설치됩니다.
화면 제어(🖥️)까지 쓰려면 아래 권장 패키지를 함께 설치하세요(없어도 앱은 정상 동작).

```bash
sudo apt install xdotool scrot wmctrl
```

(`xdotool`·`wmctrl` = 클릭·입력·창 제어, `scrot` = 화면 캡처. `scrot` 대신 `gnome-screenshot`,
`imagemagick`(`import`), `grim`(Wayland), `maim`, `spectacle`, `xfce4-screenshooter` 가 있으면 자동으로 찾아 씁니다.)
설치 후 **앱 메뉴에서 “AI 사이드바”** 를 누르거나, 터미널에서 `ai-bar` 를 실행하면 됩니다.

패키지가 설치하는 것:

| 경로 | 내용 |
|---|---|
| `/usr/bin/ai-bar` | 실행 런처 (`python3 /usr/share/ai-bar/ai_bar.py`) |
| `/usr/share/ai-bar/ai_bar.py` | 본체(단일 파일 앱) |
| `/usr/share/applications/ai-bar.desktop` | 앱 메뉴 항목 |
| `/usr/share/icons/hicolor/256x256/apps/ai-bar.png` | 아이콘 |
| `/usr/share/doc/ai-bar/` | README, LICENSE, copyright |

제거: `sudo apt remove ai-bar`

### 방법 B — 그냥 실행 (설치 없이)

```bash
sudo apt install -y python3-tk        # tkinter 만 있으면 됨 (이미 있으면 생략)
python3 ai_bar.py
```

> tkinter 가 없으면 `ModuleNotFoundError: No module named 'tkinter'` 또는
> `libtk8.6.so: cannot open shared object file` 이 납니다. 위 한 줄이면 해결됩니다.

---

## 2. 처음 3단계

1. **Ollama 준비** (로컬 모델을 쓸 때, 인터넷 되는 곳에서 한 번만)

   ```bash
   ollama serve                      # 이미 서비스로 떠 있으면 생략
   ollama pull qwen2.5-coder:1.5b    # CPU에서 가장 빠른 축 (1.5B)
   ollama pull qwen2.5-coder:3b      # 조금 복잡한 작업용
   ollama pull llava:7b              # 사진(이미지) 첨부를 쓰려면 비전 모델
   ```

   ※ 오프라인 미니PC라면 **테더링을 켠 상태에서 한 번만** 받아두면 이후엔 인터넷 없이 동작합니다.

2. **앱 실행** → 상단 `⚙` → **모델** 목록이 자동으로 뜹니다(`http://localhost:11434/api/tags`).
   목록이 안 보이면 `🔄` 를 누르세요. 첫 실행 시 모델이 비어 있으면 자동으로 하나 골라둡니다.

3. **말 걸어보기**

   ```
   디스크 용량 확인해줘
   10MB 넘는 파일 찾아줘
   이 폴더 최근 커밋 5개 보여줘
   ollama 서비스 살아있는지 확인해줘
   ```

---

## 3. 조작 방식

AI가 리눅스 작업이 필요하다고 판단하면 이렇게 답합니다.

```
확인합니다.
```bash
df -h
```
```

앱이 ```` ```bash ```` 블록(또는 `[CMD]...[/CMD]`)을 찾아 명령만 실행합니다. `python` 등 다른 언어 블록은 실행하지 않습니다.

- **자동 실행 OFF**(기본): 명령 아래 **▶ 실행** 버튼이 생깁니다. 직접 눌러 실행하세요.
- **자동 실행 ON**(⚙ → “자동 실행”): 바로 실행하고, 결과를 모델에 보내 **1회 후속 요약/다음 단계**를 받습니다.
- **연속 실행 제한**: 한 번의 요청에서 자동 실행은 최대 **3회**(⚙ 에서 조절). 그 이상 필요하면 ▶ 버튼으로 넘어갑니다.
- **■ 중지**: 생성·실행 중 언제든 멈춥니다.
- 명령은 `stdin` 없이 실행되고(대화형 명령이 멈추지 않음) 기본 제한 시간 120초, 출력은 앞뒤만 남기고 잘라 표시합니다.

안전장치 기본값: 시스템 프롬프트가 “삭제·설치·sudo·재부팅은 먼저 묻기”를 지시하고, 자동 실행은 기본 OFF입니다.
장난감 PC라면 ⚙ 에서 자동 실행을 켜고 쓰면 됩니다(권한은 앱을 실행한 사용자 권한 그대로).

---

## 4. 설정 (⚙)

| 항목 | 설명 |
|---|---|
| **공급자** | `ollama` / `openai` / `anthropic` 중 선택. 하단 `▾` 메뉴에서도 즉시 변경 |
| **Ollama 주소** | 기본 `http://localhost:11434`. `연결`·`🔄` 로 `/api/tags` 모델 목록 자동 로드 |
| **OpenAI 호환** | Base URL(기본 `https://api.openai.com/v1`), API Key, 모델. `/v1/models` 로 목록 시도, 실패하면 모델명 직접 입력 |
| **Anthropic** | Base URL(기본 `https://api.anthropic.com`), API Key, 모델(`claude-3-5-haiku-latest` 등) |
| **자동 실행** | 확인 없이 바로 셸 실행 |
| **🖥️ 화면 제어(GUI)** | AI가 `[SCREENSHOT]` 으로 화면을 요청할 수 있게 함. 켜면 프롬프트에 안내 3줄이 붙고, 아래에 감지된 캡처 도구·`xdotool`·`wmctrl` 유무가 표시됨 |
| **항상 위** | 다른 창 위에 고정 (상단 체크박스와 동일) |
| **연속 실행 / num_ctx / num_predict** | 자동 실행 최대 횟수, 문맥 길이, 응답 최대 토큰 (작을수록 빠름) |

**OpenAI 호환 예시** (Groq·OpenRouter·Gemini 모두 같은 방식)

| 서비스 | Base URL | 모델 예 |
|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| OpenRouter | `https://openrouter.ai/api/v1` | `anthropic/claude-3.5-haiku` |
| Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.0-flash` |

### 설정 파일과 API 키 보호

경로: `~/.config/linux-ai-bar/config.json` (또는 `XDG_CONFIG_HOME`, `AI_BAR_CONFIG` 환경변수로 변경)

- 파일 권한 **0600**, 폴더 **0700** 으로 저장합니다 — 같은 PC의 다른 사용자 계정이 키를 읽지 못합니다.
- 키는 화면에 `•` 로 가려지고, ⚙ 의 “키 표시”를 눌러야 보입니다. 채팅창·로그에는 절대 출력하지 않습니다.
- `AI_BAR_CONFIG=/tmp/test.json ai-bar` 처럼 설정 파일 위치를 바꿔 여러 프로필을 쓸 수 있습니다.

자주 건드리는 값(직접 편집): `width`(폭, 기본 380), `borderless`(제목표시줄 없는 바 형태, 기본 false = 일반 창),
`history_limit`(전송할 최근 메시지 수), `timeout`(응답 대기 초), `command_timeout`(명령 제한 시간 초).

`borderless` 는 **1.1.1 부터 기본이 `false`(일반 창)** 입니다. 1.1.0 이하에서 저장된 설정 파일에 남아 있던
`"borderless": true` 는 사용자가 고른 값이 아니라 옛 기본값이므로, 1.1.1 이 처음 실행될 때 한 번만
`false` 로 옮깁니다(`"config_rev": 2` 를 파일에 기록). 그 뒤 다시 `"borderless": true` 로 바꾸면 그 설정은
유지되며, 이때도 입력창·창 클릭 시 포커스를 강제로 주는 보강이 동작합니다.

---

## 5. 단축키 · 창 조작

| 동작 | 방법 |
|---|---|
| 전송 | `Enter` (또는 `전송 ⏎` / `Ctrl+Enter`) |
| 줄바꿈 | `Shift+Enter` |
| 복사 | 채팅창 **우클릭 → 선택 복사 / 전체 복사** |
| 창 이동 | 상단의 모델명 부분을 **끌어서** 이동 (일반 창은 제목표시줄로도 이동, `borderless: true` 면 상단바로만) |
| 닫기 | 상단 `✕` |
| 새 대화 | 상단 `＋` (대화 기록·첨부 초기화) |
| 모델/백엔드 교체 | 하단 `▾` → 공급자 또는 모델 선택 |
| 현재 화면 첨부 | 입력창 옆 📷 (또는 🖥️ 를 켜고 AI에게 “화면 보고 …”) |

명령줄 옵션: `ai-bar --provider openai --model gpt-4o-mini --width 420`, `ai-bar --version`

---

## 6. 사진·파일 첨부 (📎)

- **이미지**(`.png .jpg .jpeg .webp .gif`): base64 로 `images` 배열에 실어 보냅니다.
  → **비전 모델**이 필요합니다 (`llava`, `gemma3`, `qwen2.5vl`, 또는 `gpt-4o-mini`·`claude-3-5-haiku` 같은 클라우드 모델).
  → 이미지를 지원하지 않는 모델이면 앱이 “비전 모델로 바꾸세요”라고 안내합니다.
- **텍스트/코드**(`.txt .md .py .sh .json .yaml .log .csv` 등): 경로·크기와 **내용 앞 2000자**를 프롬프트에 함께 넣습니다(토큰 절약).
  이진 파일은 내용 없이 경로만 전달합니다.
- 첨부는 최대 4개, 입력창 위 **칩**의 `✕` 로 하나씩 제거합니다. 이미지 1개당 최대 8MB.

---

## 7. 화면 제어 (🖥️) — 스크린샷 · 클릭·입력

상단 **🖥️** 토글이나 ⚙ 의 “🖥️ 화면 제어(GUI)” 체크박스로 켭니다. 기본은 **OFF** 입니다.

- **OFF (기본)**: 시스템 프롬프트가 기존 그대로(약 130토큰)입니다. 0.5B~3B 모델 속도를 위해 화면 관련 지시가 한 줄도 들어가지 않습니다.
- **ON**: 프롬프트에 짧은 안내 3줄만 붙습니다(해상도, `[SCREENSHOT]`, `xdotool`/`wmctrl` 사용법, 결제·삭제·전송 전 확인).

동작 흐름:

1. AI가 화면을 봐야 하면 답에 `[SCREENSHOT]` 만 씁니다(예: “이미지를 보겠습니다. [SCREENSHOT]”).
2. 앱이 자동으로 현재 화면을 찍어 **다음 턴에 이미지로 첨부**합니다 — 설치된 캡처 도구를 `scrot → gnome-screenshot → import → grim → spectacle → maim → xfce4-screenshooter` 순으로 자동 탐지합니다.
3. 그 화면을 본 AI가 클릭·입력을 제안합니다.

    AI: 버튼이 보입니다.
    ```bash
    xdotool mousemove 640 480 click 1
    ```

제한과 안전장치:

- 한 번의 요청에서 자동 캡처는 **최대 2회**(`max_screenshots`, 설정 파일에서 조절), 자동 실행은 최대 3회.
- 🖥️ 가 꺼져 있으면 `[SCREENSHOT]` 은 무시되고 채팅창에 안내가 뜹니다 — 캡처 도구가 없어도 오류 없이 동작합니다.
- 캡처 도구가 없으면 `sudo apt install scrot` 안내, `xdotool`/`wmctrl` 이 없으면 해당 안내가 표시됩니다.
- 결제·삭제·전송 같은 동작은 시스템 프롬프트가 “먼저 묻기”를 지시합니다(자동 실행 OFF 기본값과 함께 이중 안전).
- **비전 모델이 필요합니다.** `llava`, `gemma3`, `qwen2.5vl`, `moondream`, `llama3.2-vision`, 또는 `gpt-4o-mini`·`claude-3-5-haiku` 같은 클라우드 모델. 텍스트 전용 모델을 고른 상태에서 🖥️ 를 켜면 채팅창이 “이 모델은 화면을 볼 수 없습니다”라고 알려줍니다.
- Wayland 에서는 `grim` 이 가장 잘 동작합니다(`sudo apt install grim`). `xdotool` 은 X11 전용입니다.

📷 **수동 캡처**: 🖥️ 를 켜지 않아도, 입력창 옆 📷 을 누르면 지금 화면을 한 장 찍어 첨부합니다(📎 와 같은 칩으로 표시, `✕` 로 제거). “이 화면 뭐가 문제야?”처럼 필요할 때만 쓰면 됩니다.

---

## 8. 왜 빠른가 (i5-8250U 최적화)

| 항목 | 값 |
|---|---|
| 시스템 프롬프트 | 약 **130 토큰** (Goose 등은 수천 토큰) |
| 대화 기록 전송 | 최근 **8개** 메시지만 (`history_limit`) |
| 문맥 | `num_ctx 2048`, 응답 `num_predict 400` |
| 표시 | `/api/chat` `stream:true` → 글자 나오는 대로 즉시 표시 |
| 모델 유지 | `keep_alive: 30m` (모델 재로딩 지연 방지) |
| 이전 이미지 | 지난 턴의 이미지는 프롬프트에서 제거 |
| 화면 제어 | 기본 OFF — 켰을 때만 안내 3줄, 캡처도 AI가 요청할 때만 |

느리다면: 더 작은 모델(`qwen2.5-coder:0.5b`) → `num_ctx` 낮추기 → `history_limit` 줄이기 순으로 조정하세요.

---

## 9. 문제 해결

| 증상 | 해결 |
|---|---|
| `No module named 'tkinter'`, `libtk8.6.so` 오류 | `sudo apt install -y python3-tk` |
| “Ollama에 연결할 수 없습니다” | `ollama serve` 실행, ⚙ 의 주소 확인(`http://localhost:11434`) |
| 모델 목록이 비어 있음 | `ollama list` 로 확인 후 `ollama pull <모델>`, ⚙ `🔄` |
| `model not found` | 모델 태그까지 정확히 입력 (`qwen2.5-coder:1.5b`) |
| `HTTP 401` | API 키 확인·재입력 |
| `HTTP 429` | 무료 할당량/잔액 소진 — 다른 키나 로컬 모델로 전환 |
| 사진을 못 읽음 | 비전 모델로 변경 |
| 📷·`[SCREENSHOT]` 이 “캡처 도구가 없습니다” | `sudo apt install scrot` (Wayland는 `grim`) |
| 클릭·입력이 안 됨 | `sudo apt install xdotool wmctrl` (X11 세션인지 확인) |
| 창이 화면에 안 보임 | 다른 모니터 설정이면 `ai-bar --width 380` 재실행, 상단을 끌어 이동 |
| 입력창에 글자가 안 써지거나 한글이 안 들어감 (1.1.0) | 1.1.1 로 업데이트하면 해결됩니다 — 기본이 일반 창으로 바뀌고, 설정 파일의 옛 `"borderless": true` 는 한 번만 자동으로 `false` 로 옮겨집니다 |
| (Wayland·일부 WM) 바 형태를 쓰고 싶어 `"borderless": true` 로 둔 경우 | 클릭하면 포커스를 강제로 주지만, 입력이 계속 막히면 `false`(기본)로 되돌리세요. 위치는 직접 끌어 맞추면 됩니다 |
| 한글이 네모로 보임 | `sudo apt install -y fonts-noto-cjk` |

---

## 10. 개발 · 테스트

```bash
python3 -m py_compile ai_bar.py                 # 문법 검증
python3 -m unittest discover -s tests -v        # 135개 테스트 (GUI 불필요)
```

- `tests/test_logic.py`: 명령 블록 파싱, `/api/tags`·`/v1/models` 파싱, 스트리밍, 자동 실행 한도(3회),
  첨부 처리, 설정 0600 권한, Provider 변환(OpenAI content parts·Anthropic system/messages),
  화면 제어(프롬프트 분기, `[SCREENSHOT]` 캡처·첨부·턴당 한도, 캡처 도구 탐지·실패 처리), GUI 스모크
- `tests/fake_tk.py`: 화면 없는 환경에서 tkinter 위젯을 대신하는 스텁 → 실제 GUI 코드를 그대로 구동해 검증
  (📷 버튼 첨부, 🖥️ 토글·프롬프트 전환, `[SCREENSHOT]` 이벤트 렌더링, ⚙ 체크박스 저장까지)
- 목 서버: 테스트가 `127.0.0.1` 에 Ollama/OpenAI/Anthropic 대역 HTTP 서버를 띄워 실제 요청·응답을 확인

### .deb 다시 만들기

```bash
./packaging/build_deb.sh                 # ai-bar_1.1.1_all.deb 생성
dpkg-deb --info    ai-bar_1.1.1_all.deb  # 메타데이터 확인 (Recommends: xdotool, scrot, wmctrl)
dpkg-deb --contents ai-bar_1.1.1_all.deb # 포함 파일 확인
VERSION=1.1.2 ./packaging/build_deb.sh   # 버전 올리기
```

---

## 11. 변경 이력

### 1.1.1 — 입력 포커스 수정 (우분투에서 글자가 안 써지던 문제)

- **기본을 일반 창으로**: `borderless` 기본값 `true` → `false`. `overrideredirect(True)` 창은 일부 X11/Wayland 환경에서
  창 관리자가 키보드 포커스를 주지 않아 입력창에 글자(특히 한글 IME)가 들어가지 않았습니다. 오른쪽 끝 배치
  (`380x{화면높이}+{화면폭-380}+0`)와 **항상 위**는 그대로입니다.
- **클릭 포커스 보강**: `"borderless": true` 를 직접 켠 경우에도 입력창·창·설정창을 클릭하면 `focus_force()` +
  `focus_set()` 으로 포커스를 강제로 주고, 창이 뜬 뒤 입력창에 한 번 더 포커스를 줍니다.
- **설정 마이그레이션**: 1.1.0 이하가 저장한 `"borderless": true`(옛 기본값)는 1.1.1 첫 실행 때 한 번만 `false` 로
  옮기고 `"config_rev": 2` 를 기록합니다. 이후 직접 켠 값은 유지됩니다.
- 테스트 9개 추가(총 **135개**): borderless 기본값·마이그레이션·문자열 처리, 클릭 포커스, 설정창 포커스.

### 1.1.0 — 화면 제어(GUI) 통합

- 🖥️ **화면 제어 토글**(상단 · ⚙ 설정): 켜면 프롬프트에 안내 3줄만 추가, 끄면 기존 ≈130토큰 프롬프트 그대로
- 📷 **수동 캡처 버튼**: 지금 화면을 찍어 바로 첨부
- `[SCREENSHOT]` **자동 캡처·첨부**: AI가 화면을 요청하면 설치된 캡처 도구로 찍어 다음 턴에 이미지로 전달(턴당 최대 2회)
- 캡처 도구·`xdotool`·`wmctrl` 자동 탐지와 설치 안내, 비전 모델 여부 힌트
- `Recommends: xdotool, scrot, wmctrl` — `sudo apt install xdotool scrot wmctrl` 권장
- GUI 스모크 테스트 10개 추가(총 126개)

### 1.0.0 — 첫 공개

- 오른쪽 세로 바 채팅, Ollama·OpenAI 호환·Claude 3백엔드, `bash` 블록 실행 + 결과 회신,
  📎 첨부, 하단 모델 바, 설정 0600 보관

---

## 12. 라이선스

MIT © 2026 Jeonghoon Kim — [LICENSE](LICENSE)
