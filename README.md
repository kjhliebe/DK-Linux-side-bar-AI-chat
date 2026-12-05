# AI Bar — 리눅스 AI 사이드바

화면 **오른쪽 세로 바**에 붙는 초경량 AI 채팅창. 대화하면서 리눅스를 직접 조작합니다.
단일 파이썬 파일 + 표준 라이브러리만 사용하고, `pip install` 은 필요 없습니다.

- **백엔드 3가지**: 로컬 `Ollama`(기본) · `OpenAI 호환`(OpenAI, Groq, OpenRouter, Gemini) · `Anthropic Claude`
- **명령 실행**: AI가 ```` ```bash ```` 블록으로 낸 명령을 실행하고 결과(stdout/stderr)를 다시 모델에 전달
- **저사양 최적화**: 시스템 프롬프트 약 130토큰, 스트리밍 표시 → i5-8250U 같은 CPU에서도 0.5B~3B 모델이 빠릿하게
- **사진·파일 첨부**: 📎 로 이미지/텍스트 파일을 붙이고 입력창 위 칩으로 확인·제거
- **화면 제어**(선택, 🖥️): 켜면 AI가 `[SCREENSHOT]` 으로 화면을 요청해 보고, `xdotool`/`wmctrl` 로 클릭·입력. 꺼 두면 프롬프트가 그대로 가벼움
- **📷 화면 캡처 버튼**: 지금 화면을 한 번 찍어 바로 첨부 (비전 모델에서 “이 화면 설명해줘”)
- **🧷 서랍(auto-hide)** *(1.2.0, 1.2.1 수정)*: 창 왼쪽 가장자리(16px)에 마우스를 올리면 `▶` 가 나타나고, 누르면 화면 오른쪽 끝의 얇은 탭(20px)으로 접힙니다. 상단 바 `✕` 옆의 `▶` 로도 언제든 한 번에 접을 수 있고, 탭의 `◀` 를 누르면 입력창 포커스와 함께 다시 펼쳐집니다
- **모델 로드 진행률** *(1.2.0)*: CPU에서 모델이 처음 메모리에 올라가는 동안 `모델 불러오는 중… 65% (4s)` 처럼 %·경과 시간·게이지를 보여주고, 첫 토큰이 오면 100% 후 스트리밍으로 전환
- **다국어** *(1.2.0)*: ⚙ 설정 → 언어에서 `한국어 · English · 日本語 · 中文` 선택, 저장 즉시(재시작 없이) UI 전체에 반영
- **하단 모델 바**: `🤖 ollama · qwen2.5-coder:1.5b` 처럼 아주 작게 표시, `▾` 로 즉시 모델/백엔드 교체
- **명령어 복사** *(1.2.2)*: 명령어(`$ …`)를 **읽기 전용 블록**으로 그려 마우스로 드래그 선택 → `Ctrl+C` (또는 우클릭 → 선택 복사 / 전체 복사)로 복사합니다. 회색 본문과 똑같이 동작합니다
- **답변 복사 아이콘** *(1.2.3)*: 답변마다 말풍선 아래 오른쪽에 **단색 선 모양 복사 아이콘**(GTK `edit-copy-symbolic` 느낌)이 붙습니다. 한 번 누르면 그 답변이 **통째로 클립보드**로 복사되고, 아이콘이 잠깐 초록 체크로 바뀝니다(컬러 이모지 아님 · 배포판·테마와 무관하게 같은 모양)
- **본문 선택 복사** *(1.2.3)*: 말풍선 글자를 마우스로 드래그해 원하는 부분만 골라 `Ctrl+C`, 또는 우클릭 → `선택 복사` / `전체 복사`. 채팅창 커서가 텍스트 모양이라 선택되는 곳인지 바로 보입니다
- **툴팁 정리** *(1.2.2)*: `✕ ＋ ⚙ 🖥️ 📎 📷 ▾ ◀ ▶` 툴팁이 서랍을 접거나 포커스를 옮겨도 바탕화면에 남지 않습니다(새 툴팁·클릭·포커스 이동·접기마다 전부 지움). 번역이 빠진 툴팁 키도 없습니다
- **sudo 암호 창** *(1.2.2)*: `sudo` 명령이 암호를 기다리면 작은 입력 창이 떠서 받아 갑니다(터미널 없이 동작, 암호는 메모리에만). `xdotool`·`scrot` 는 deb 의 **Depends** 로 자동 설치

```
┌──────────────────────────────┐
│ qwen2.5-coder:1.5b  항상위 🖥️ ⚙ ＋ ▶ ✕│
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
│ 🤖 ollama · qwen2.5-coder:1.5b ▾  v1.2.3 │
└──────────────────────────────┘
```

```
펼침                    서랍(접힘)
▶│  (창 전체)          │화면 오른쪽 끝에 20px 탭
 │  …                  │              ◀ ← 누르면 다시 펼쳐짐
```

---

## 1. 설치 (1분)

### 방법 A — deb 패키지 (권장)

```bash
sudo apt install ./ai-bar_1.2.3_all.deb
```

`python3`, `python3-tk` 와 함께 화면 제어 도구 **`xdotool`·`scrot`** 도 자동으로 함께 설치됩니다
(`Depends`). 아래 명령은 이미 설치돼 있으면 조용히 넘어갑니다.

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
- **명령어 복사** *(1.2.2)*: 노란 `$ 명령` 블록을 마우스로 드래그해 `Ctrl+C`, 또는 우클릭 → 선택 복사 / 전체 복사.
- **답변 복사** *(1.2.3)*: 답변 말풍선 아래 오른쪽의 **단색 복사 아이콘**을 한 번 누르면 그 답변 전체가 클립보드로 들어갑니다(초록 체크로 잠깐 바뀜). 답변 안의 글자는 드래그로 부분 선택 → `Ctrl+C` 도 그대로 됩니다.
- **sudo 명령** *(1.2.2)*: 관리자 권한이 필요하면(`sudo -n true` 가 실패) 작은 암호 입력 창이 뜹니다.
  받은 암호는 `SUDO_ASKPASS` 도우미로만 넘기고(실행 직후 삭제) 앱 메모리에 5분 재사용하며, 설정 파일에는 저장하지 않습니다.

안전장치 기본값: 시스템 프롬프트가 “삭제·설치·sudo·재부팅은 먼저 묻기”를 지시하고, 자동 실행은 기본 OFF입니다.
장난감 PC라면 ⚙ 에서 자동 실행을 켜고 쓰면 됩니다(권한은 앱을 실행한 사용자 권한 그대로).

---

## 4. 설정 (⚙)

| 항목 | 설명 |
|---|---|
| **언어 (Language)** *(1.2.0)* | `한국어 (ko)` / `English (en)` / `日本語 (ja)` / `中文 (zh)`. 저장하면 재시작 없이 상단 바·설정·버튼·상태 메시지가 바로 바뀝니다. 기본값 `ko` |
| **공급자** | `ollama` / `openai` / `anthropic` 중 선택. 하단 `▾` 메뉴에서도 즉시 변경 |
| **Ollama 주소** | 기본 `http://localhost:11434`. `연결`·`🔄` 로 `/api/tags` 모델 목록 자동 로드 |
| **OpenAI 호환** | Base URL(기본 `https://api.openai.com/v1`), API Key, 모델. `/v1/models` 로 목록 시도, 실패하면 모델명 직접 입력 |
| **Anthropic** | Base URL(기본 `https://api.anthropic.com`), API Key, 모델(`claude-3-5-haiku-latest` 등) |
| **자동 실행** | 확인 없이 바로 셸 실행 |
| **🖥️ 화면 제어(GUI)** | AI가 `[SCREENSHOT]` 으로 화면을 요청할 수 있게 함. 켜면 프롬프트에 안내 3줄이 붙고, 아래에 감지된 캡처 도구·`xdotool`·`wmctrl` 유무가 표시됨 |
| **🧷 서랍** *(1.2.0)* | 창 왼쪽 가장자리의 `▶`(또는 상단 바 `✕` 옆의 `▶`)로 오른쪽 끝 얇은 탭에 접기(자동 숨김). 기본 켜짐. 끄면 왼쪽 핸들(16px)이 사라지고 상단 `▶` 도 비활성, 항상 펼친 상태로 둠 |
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
`language`(`ko`/`en`/`ja`/`zh`), `drawer`(서랍 on/off, 기본 true), `drawer_tab_width`(접힌 탭 폭, 기본 20),
`drawer_handle_width`(왼쪽 핸들 폭, 기본 16 — 1.2.0 의 기본값 12 는 자동으로 16 이 됨), `drawer_alpha_idle`/`drawer_alpha_hover`(탭 투명도 0.25 → 0.85),
`warmup_load_seconds`/`warmup_ready_seconds`(진행률 곡선의 시간 상수, 기본 3.0 / 0.8초),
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
| 복사 | ① 답변 아래 **복사 아이콘**을 누르면 그 답변 전체 *(1.2.3)* ② 채팅창·**명령어 블록**을 마우스로 드래그 → `Ctrl+C`, 또는 **우클릭 → 선택 복사 / 전체 복사** |
| 창 이동 | 상단의 모델명 부분을 **끌어서** 이동 (일반 창은 제목표시줄로도 이동, `borderless: true` 면 상단바로만) |
| 닫기 | 상단 `✕` |
| 새 대화 | 상단 `＋` (대화 기록·첨부 초기화) |
| 모델/백엔드 교체 | 하단 `▾` → 공급자 또는 모델 선택 |
| 서랍으로 접기 *(1.2.0)* | 상단 `✕` 옆의 `▶` 를 누르거나, 창 왼쪽 가장자리(16px)에 마우스를 올려 나타나는 `▶` / 핸들 아무 곳이나 클릭 |
| 서랍에서 다시 열기 *(1.2.0)* | 화면 오른쪽 끝 탭의 `◀` 클릭 (입력창 포커스 복원) |
| 언어 바꾸기 *(1.2.0)* | ⚙ 설정 → 언어 (Language) → 저장 |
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

## 8. 서랍 · 로딩 진행률 · 언어 (1.2.0 / 서랍 1.2.1 수정)

### 🧷 서랍 (auto-hide drawer)

화면 오른쪽을 계속 차지하지 않도록, 바를 화면 오른쪽 끝의 얇은 탭으로 접어 둘 수 있습니다.

1. 창이 펼쳐져 있을 때 **상단 바 `✕` 옆의 `▶`** 를 누르거나, **왼쪽 가장자리(기본 16px)** 에 마우스를 올려 나타나는 `▶` 를 누릅니다.
2. `▶` 를 누르면 메인 창이 숨고, **화면 오른쪽 끝에 폭 20px 탭**만 남습니다.
3. 탭에 마우스를 올리면 `◀` 가 선명해지고(투명도 0.25 → 0.85), **클릭하면 입력창 포커스를 되살려** 다시 펼쳐집니다.

- 1.2.0 에서는 실제 우분투 `tkinter` 에 없는 속성(`.packed`)을 써서 왼쪽 `▶` 가 아예 뜨지 않았습니다. 1.2.1 은 배치 여부를 `winfo_manager()` 와 명시적 플래그로만 판단합니다(회귀 테스트 포함).
- 핸들은 16px 로 넓혔고, 마우스를 올리면 핸들 영역이 밝아져 잡기 쉽습니다. **핸들 아무 곳이나 눌러도** 접힙니다.
- 우분투 창틀의 리사이즈 경계와 헷갈리지 않도록 상단 바 `✕` 옆에도 같은 `▶` 를 두었습니다(서랍을 끄면 이 버튼도 비활성).
- 반투명은 `-alpha` 를 지원하는 X11/Wayland 컴포지터에서 동작하고, 지원하지 않으면 **어두운 불투명 탭**으로 깔끔하게 대체됩니다(오류 없음). 탭 창은 `overrideredirect` · `-topmost` · `-alpha` 를 각각 따로 감싸 하나가 실패해도 탭은 반드시 뜨도록 했습니다.
- 기본은 켜짐. ⚙ 설정의 **🧷 서랍** 체크를 끄면 왼쪽 핸들이 사라지고 항상 펼친 상태가 됩니다(재시작 없이 바로 적용).
- `borderless: true` 여부와 관계없이 동작하며, 펼칠 때 `focus_force()` + `focus_set()` 로 포커스를 복원합니다.

### ⏳ 모델 로드 진행률

CPU 에서 모델이 처음 메모리에 올라갈 때 몇 초씩 기다리는 동안, 하단 상태 바에 진행률이 표시됩니다.

```
모델 불러오는 중… 46% (2s)   ← 모델이 아직 메모리에 없을 때(/api/ps 로 확인)
응답 준비 중… 68% (1s)       ← 이미 올라와 있고 첫 토큰만 기다릴 때
100% · 응답 시작             ← 첫 토큰 도착, 바로 스트리밍으로 전환
```

- Ollama `/api/ps` 로 **이미 올라온 모델인지** 먼저 확인해, 로딩이면 느린 곡선(≈3초), 준비만 되면 빠른 곡선(≈0.8초)을 씁니다.
- 진행률은 첫 토큰 전까지 **최대 95%** 까지만 올라가 “멈춘 100%”처럼 보이지 않고, 스트림에 실측 %(completed/total, 모델 다운로드 등)가 있으면 그 값을 그대로 표시합니다.
- 경과 시간이 함께 표시되고(`(4s)`), 상태 바 아래 **얇은 게이지 바**가 같이 채워집니다. 응답이 곧바로 오면 진행률은 표시되지 않습니다(깜박임 없음).
- 곡선의 빠르기는 설정 파일의 `warmup_load_seconds` / `warmup_ready_seconds` 로 조절합니다.

### 🌐 언어 (i18n)

⚙ 설정 맨 위 **언어 (Language)** 에서 `한국어 (ko)` · `English (en)` · `日本語 (ja)` · `中文 (zh)` 를 고르고 저장하면,
**재시작 없이** 상단 바·버튼·상태 메시지·설정 창·툴팁·모델 안내 문구가 그 언어로 바뀝니다.

- 기본값은 `ko` 이며, 기존 설정 파일(`language` 키 없음)은 자동으로 한국어로 동작합니다(호환).
- 아이콘만 있는 버튼(`✕ ＋ ⚙ 🖥️ 📎 📷 ▾`, 서랍의 `▶ ◀`)에는 **현재 언어로 툴팁**이 뜨고, 언어를 바꾸면 툴팁도 바뀝니다.
- 시스템 프롬프트(모델에게 보내는 ≈130토큰 지시문)는 속도·일관성을 위해 한국어 그대로 둡니다 — 화면에 보이는 UI 글자만 번역합니다.
- 번역 사전은 `ai_bar.py` 의 `TEXT` 한 곳에 모여 있습니다(키 하나에 4개 언어).

---

## 9. 왜 빠른가 (i5-8250U 최적화)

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

## 10. 문제 해결

| 증상 | 해결 |
|---|---|
| `No module named 'tkinter'`, `libtk8.6.so` 오류 | `sudo apt install -y python3-tk` |
| “Ollama에 연결할 수 없습니다” | `ollama serve` 실행, ⚙ 의 주소 확인(`http://localhost:11434`) |
| 모델 목록이 비어 있음 | `ollama list` 로 확인 후 `ollama pull <모델>`, ⚙ `🔄` |
| `model not found` | 모델 태그까지 정확히 입력 (`qwen2.5-coder:1.5b`) |
| `HTTP 401` | API 키 확인·재입력 |
| `HTTP 429` | 무료 할당량/잔액 소진 — 다른 키나 로컬 모델로 전환 |
| 사진을 못 읽음 | 비전 모델로 변경 |
| 📷·`[SCREENSHOT]` 이 “캡처 도구가 없습니다” | `sudo apt install scrot` (Wayland는 `grim`). deb 로 설치했다면 1.2.2 부터 자동 설치됩니다 |
| 클릭·입력이 안 됨 / `/bin/sh: 1: xdotool: not found` | 1.2.2 부터 `xdotool`·`scrot` 가 deb 의 **Depends** 로 함께 설치됩니다. 수동: `sudo apt install xdotool wmctrl` (X11 세션인지 확인) |
| `sudo: 암호를 읽으려면 터미널이 필요합니다` *(1.2.1 이하)* | 1.2.2 는 sudo 명령 전에 **암호 입력 창**을 띄워 받아 갑니다(터미널 불필요, 암호는 메모리에만). 이 창이 뜨지 않으면 1.2.2 로 업데이트하세요 |
| 노란 명령어(`$ …`)를 드래그해도 복사가 안 됨 *(1.2.1 이하)* | 1.2.2 는 명령어를 읽기 전용 블록으로 그려 **드래그 → Ctrl+C** 가 됩니다. 클릭한 뒤 `Ctrl+C`, 또는 우클릭 → 선택 복사 |
| `서랍으로 접기`·`서랍에서 열기` 툴팁이 화면에 계속 떠 있음 *(1.2.1 이하)* | 1.2.2 에서 고쳤습니다 — 새 툴팁·클릭·포커스 이동·서랍 접기마다 모든 툴팁을 지웁니다 |
| 툴팁에 `tip.new_chat` 같은 키가 그대로 보임 *(1.2.1 이하)* | 1.2.2 에서 번역을 채웠습니다(한/영/일/중). 번역 키 누락은 테스트가 전수 검사합니다 |
| 답변을 통째로 복사하려고 매번 드래그해야 함 *(1.2.2 이하)* | 1.2.3 부터 답변마다 말풍선 아래 오른쪽에 **단색 복사 아이콘**이 붙습니다. 한 번 누르면 그 답변 전체가 복사됩니다 |
| `Ctrl+C` 를 눌렀는데 아무것도 복사되지 않음 | 채팅 본문을 **한 번 누른 뒤** 드래그해 선택하고 `Ctrl+C` 하세요. 1.2.3 은 채팅창에 `Ctrl+C` 를 직접 연결해 포커스가 어디에 있든 동작합니다 |
| 창이 화면에 안 보임 | 다른 모니터 설정이면 `ai-bar --width 380` 재실행, 상단을 끌어 이동 |
| 서랍 탭이 반투명이 아니라 까만 탭으로 보임 | 그 환경(컴포지터/WM)이 `-alpha` 를 지원하지 않는 것입니다. 의도된 폴백이며 그대로 쓰면 됩니다 |
| 서랍 `▶` 가 안 보임 (1.2.0) | 1.2.1 로 업데이트하면 해결됩니다 — 실제 `tkinter` 에 없는 `.packed` 를 읽던 버그였고, 이제 상단 `✕` 옆 `▶` 로도 접을 수 있습니다 |
| 서랍이 불필요함 | ⚙ 설정 → **🧷 서랍** 체크를 끄면 왼쪽 핸들이 사라집니다(기본 켜짐) |
| UI 가 영어/일어/중국어로 보임 | ⚙ 설정 → **언어 (Language)** → `한국어 (ko)` 저장 |
| `모델 불러오는 중… 95%` 에서 잠깐 머무름 | 첫 토큰을 기다리는 중입니다(정상). 계속 95% 라면 `ollama ps` 로 모델 상태·CPU 사양을 확인하세요 |
| 입력창에 글자가 안 써지거나 한글이 안 들어감 (1.1.0) | 1.1.1 로 업데이트하면 해결됩니다 — 기본이 일반 창으로 바뀌고, 설정 파일의 옛 `"borderless": true` 는 한 번만 자동으로 `false` 로 옮겨집니다 |
| (Wayland·일부 WM) 바 형태를 쓰고 싶어 `"borderless": true` 로 둔 경우 | 클릭하면 포커스를 강제로 주지만, 입력이 계속 막히면 `false`(기본)로 되돌리세요. 위치는 직접 끌어 맞추면 됩니다 |
| 한글이 네모로 보임 | `sudo apt install -y fonts-noto-cjk` |

---

## 11. 개발 · 테스트

```bash
python3 -m py_compile ai_bar.py                 # 문법 검증
python3 -m unittest discover -s tests -v        # 275개 테스트 (GUI·화면 불필요)
```

- `tests/tk_api_check.py`: **실제 tkinter API 대조 검사** — 앱 코드가 위젯에 쓰는 속성/메서드가 설치된
  `tkinter` 소스에 실제로 있는지 정적으로 확인합니다(1.2.0 의 `.packed` 같은 fake 전용 이름 재발 방지).
  화면이 있는 환경에서는 `TestLiveTkSmoke` 가 진짜 `tkinter` 창으로 서랍 호버·접기/펼치기도 확인합니다(없으면 skip).
- `tests/test_logic.py`: 명령 블록 파싱, `/api/tags`·`/v1/models` 파싱, 스트리밍, 자동 실행 한도(3회),
  첨부 처리, 설정 0600 권한, Provider 변환(OpenAI content parts·Anthropic system/messages),
  화면 제어(프롬프트 분기, `[SCREENSHOT]` 캡처·첨부·턴당 한도, 캡처 도구 탐지·실패 처리),
  서랍(접기·펼치기·호버 투명도·`-alpha` 미지원 폴백), 로딩 진행률(0→95% 곡선·`/api/ps`·실측 %),
  다국어(4개 언어 사전·설정 저장·재시작 없는 전환·툴팁), GUI 스모크
- `tests/fake_tk.py`: 화면 없는 환경에서 tkinter 위젯을 대신하는 스텁 → 실제 GUI 코드를 그대로 구동해 검증
  (📷 버튼 첨부, 🖥️ 토글·프롬프트 전환, `[SCREENSHOT]` 이벤트 렌더링, ⚙ 체크박스 저장,
  서랍 접기/펼치기와 탭 투명도, 진행률 게이지·상태 문구, 언어 전환까지)
- 목 서버: 테스트가 `127.0.0.1` 에 Ollama/OpenAI/Anthropic 대역 HTTP 서버를 띄워 실제 요청·응답을 확인
  (`/api/ps` 와 “첫 응답 지연”까지 흔내서 진행률 이벤트를 검증)

### .deb 다시 만들기

```bash
./packaging/build_deb.sh                 # ai-bar_1.2.3_all.deb 생성
dpkg-deb --info    ai-bar_1.2.3_all.deb  # 메타데이터 확인 (Depends: … xdotool, scrot)
dpkg-deb --contents ai-bar_1.2.3_all.deb # 포함 파일 확인
VERSION=1.2.4 ./packaging/build_deb.sh   # 버전 올리기
```

---

## 12. 변경 이력

### 1.2.3 — 답변마다 복사 아이콘 · 본문 드래그 선택 복사

답변을 다른 곳에 붙여 넣기 위해 매번 드래그하던 일을 줄였습니다.

- **답변 복사 아이콘**: 답변이 끝날 때마다 말풍선 아래 오른쪽에 단색 선 모양 복사 아이콘을 붙입니다.
  - 한 번 누르면 **그 답변 전체**가 클립보드로 들어갑니다(모델이 보낸 글자 그대로 — 중간에 낀 명령 실행 안내·결과는 빠짐).
  - 복사하면 아이콘이 잠깐 **초록 체크**로 바뀌고 상태 바에 `복사됨` 이 표시됩니다. 마우스를 올리면 밝아지고 툴팁은 현재 언어로 나옵니다.
  - 컬러 이모지(📋) 대신 **단색 선 아이콘을 캔버스에 직접 그렸습니다** — 이모지 폰트·GTK 테마·배포판에 따라 모양이 달라지지 않고, 테마 아이콘 파일이 없어도 됩니다.
- **본문 드래그 선택 복사**: 말풍선 글자를 드래그해 원하는 부분만 선택 → `Ctrl+C`(위젯에 직접 바인딩해 초점 문제 없음), 또는 우클릭 → `선택 복사` / `전체 복사`.
  채팅창 커서를 `xterm` 모양으로 바꿔 선택되는 곳임을 알 수 있게 했습니다.
- **명령어 블록 복사**(1.2.2)는 그대로 유지됩니다.
- 버전 1.2.3(`APP_VERSION`·`build_deb.sh`·README), 테스트 19개 추가(총 275개), `ai-bar_1.2.3_all.deb` 재빌드.

### 1.2.2 — 명령어 복사 · 툴팁 잔상 · sudo 암호 창

실제 우분투 미니PC에서 1.2.1 을 쓰며 찍은 화면과 피드백에서 나온 세 가지 문제를 고쳤습니다.

- **노란 명령어를 드래그해 복사할 수 없던 문제**: 명령어는 채팅창의 색 태그로만 그려져,
  클릭이 입력창으로 포커스를 넘기고 비활성 `Text` 는 클릭으로 포커스를 받지 못해 `Ctrl+C` 가 동작하지 않았습니다.
  이제 명령어마다 **읽기 전용 `Text` 위젯(`CommandBlock`)** 을 넣고(높이 자동, `state="disabled"`),
  클릭하면 그 블록이 포커스를 가져가 **드래그 선택 → `Ctrl+C`** 와 **우클릭 → 선택 복사 / 전체 복사** 가 됩니다.
  `▶ 실행` 대기 줄도 명령을 잘라 보여 주지 않고 같은 블록으로 그려 전체를 복사할 수 있습니다.
- **툴팁이 사라지지 않던 문제**: `서랍으로 접기`·`서랍에서 열기` 툴팁이 서랍을 접어도 바탕화면에 남고,
  `tip.new_chat` 이 번역 없이 키 문자열로 보였습니다. `_Tooltip` 을 전면 점검해
  - 살아 있는 툴팁을 전역(`_Tooltip._active`)으로 추적하고 `hide_all()` 로 한 번에 지움
    (새 툴팁을 띄울 때 · `<FocusOut>` · `<Unmap>` · `<Destroy>` · `<ButtonPress>` · 서랍 접기/펼치기)
  - `<Leave>`·클릭·창 접기 시 `after` 예약을 `after_cancel` 로 취소(뒤늦게 뜨는 현상 방지)
  - 접힌 창 위에는 툴팁을 띄우지 않고, 탭 툴팁도 보관해 지울 수 있게 함
  - `tip.new_chat` 등 빠진 번역을 4개 국어로 채우고, **번역 키 전수 검사 테스트**를 추가(빠진 키·빈 번역을 잡음)
- **`xdotool: not found` · `sudo: 암호를 읽으려면 터미널이 필요합니다`**:
  - `packaging/control.in` 의 **`Depends` 에 `xdotool`, `scrot` 추가** — `sudo apt install ./ai-bar_1.2.2_all.deb`
    한 번이면 화면 제어 도구까지 함께 설치됩니다(`wmctrl`·`imagemagick`·`grim`·`gnome-screenshot` 는 `Recommends`).
  - `sudo` 명령은 실행 전에 `sudo -n true` 로 암호 필요 여부를 확인하고, 필요하면 **작은 암호 입력 창**을 띄웁니다
    (작업 스레드 ↔ 메인 스레드 이벤트 큐). 받은 암호는 `SUDO_ASKPASS` 도우미(0700, 실행 직후 삭제)로 sudo 에 전달하고,
    앱 메모리에만 5분 재사용하며 파일·설정에는 절대 저장하지 않습니다. 창을 취소하면 예전과 똑같이 동작합니다.
- 테스트 39개 추가(총 **256개**): 명령어 블록 복사·포커스·높이, 툴팁 8종(새 툴팁·클릭·포커스·접기·숨긴 창),
  번역 키 전수 검사, `uses_sudo`·askpass 도우미 권한/삭제·가짜 sudo 실행, 암호 창 스레드 전달, 패키징(Depends·버전).

### 1.2.1 — 서랍 `▶` 버튼이 안 뜨던 버그 수정

- **버그**: 실제 우분투 `tkinter` 에서 왼쪽 가장자리 `▶` 가 표시되지 않던 문제(`AttributeError: 'Button' object has no attribute 'packed'`).
  `_on_edge_enter` 가 `fake_tk` 에만 있는 `.packed` 를 읽었고, 이 예외를 `except Exception: pass` 가 삼켜 버튼이 배치되지 않았습니다.
  배치 여부 판단을 `winfo_manager()` + 명시적 플래그(`_edge_btn_shown`)로 바꾸고, 앱 전체에서 `fake_tk` 전용 속성/메서드를 전수 점검했습니다.
- **재발 방지**: `tests/fake_tk.py` 에서 `.packed` 를 없애고 실제 `tkinter` 처럼 `winfo_manager()` / `winfo_ismapped()` 만 제공합니다.
  테스트에 **실제 tkinter API 대조 검사**(`tests/tk_api_check.py` — 앱이 위젯에 쓰는 이름이 설치된 tkinter 에 있는지 정적 검사, 화면 불필요)와
  **실제 창 스모크 테스트**(화면·`python3-tk` 가 있으면 실행, 없으면 skip)를 추가했습니다.
- **접근성**: 왼쪽 핸들 폭 12px → **16px**, 호버 시 핸들 영역이 밝아지고 핸들 아무 곳이나 눌러도 접힘(1.2.0 기본값 12 는 설정에서 자동으로 16 으로 옮겨짐).
  상단 바 `✕` 옆에 **`▶`(서랍으로 접기)** 버튼 추가 — 창틀 리사이즈 경계와 헷갈리지 않고 언제든 한 번에 접을 수 있습니다.
- **탭 창 점검**: `tab_window` 의 `overrideredirect(True)` · `-topmost` · `-alpha` 를 각각 따로 감싸고, 숨긴 채 만든 뒤 보이도록 정리.
  `-alpha` 가 무시되는 컴포지터면 읽어서 확인하고 어두운 불투명 탭으로 폴백합니다.

### 1.2.0 — 서랍 · 모델 로드 진행률 · 다국어

- **🧷 서랍(auto-hide)**: 창 왼쪽 가장자리의 `▶` 로 화면 오른쪽 끝 20px 탭으로 접기, 탭의 `◀` 로 입력창 포커스와 함께 다시 펼치기.
  `-alpha` 지원 시 투명도 0.25 → 호버 0.85, 미지원 시 어두운 불투명 탭으로 폴백. ⚙ 설정에서 on/off(기본 on).
- **⏳ 모델 로드 진행률**: 첫 토큰 전 대기 시간을 `모델 불러오는 중… 65% (4s)` 처럼 상태 바 + 얇은 게이지로 표시.
  Ollama `/api/ps` 로 이미 올라온 모델인지 확인해 곡선을 바꾸고, 실측 % 가 있으면 그것을 표시. 첫 토큰에서 100% 후 스트리밍.
- **🌐 다국어(ko/en/ja/zh)**: ⚙ 설정의 언어 드롭다운. 모든 주요 UI 문구를 번역 사전(`TEXT`)으로 관리하고 저장 즉시 반영.
  `DEFAULT_CONFIG["language"] = "ko"` 로 기존 설정과 호환.
- 기존 `borderless: False` 기본값과 클릭·창 포커스 보강은 그대로 유지(입력 포커스 회귀 없음).
- 테스트 63개 추가(총 **198개**): 서랍 상태 기계·GUI·투명도·툴팁, 진행률 곡선·`/api/ps`·세션 이벤트, 4개 국어 사전·설정·실시간 전환.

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
  *(1.2.2 부터 `xdotool`·`scrot` 는 `Depends` 로 자동 설치, `wmctrl`·`imagemagick`·`grim`·`gnome-screenshot` 는 `Recommends`)*
- GUI 스모크 테스트 10개 추가(총 126개)

### 1.0.0 — 첫 공개

- 오른쪽 세로 바 채팅, Ollama·OpenAI 호환·Claude 3백엔드, `bash` 블록 실행 + 결과 회신,
  📎 첨부, 하단 모델 바, 설정 0600 보관

---

## 13. English quick guide

A single-file tkinter app that docks an ultra-light AI chat sidebar to the right edge of a Linux screen.

```bash
sudo apt install ./ai-bar_1.2.3_all.deb   # or: sudo apt install -y python3-tk && python3 ai_bar.py
ai-bar                                    # runs from the app menu as “AI Bar”
```

- **Backends**: local `Ollama` (default), any OpenAI-compatible endpoint, or the Anthropic Claude API. Pick one plus a model in ⚙.
- **Commands**: the model proposes shell commands in ```` ```bash ```` blocks; the app runs them and feeds stdout/stderr back. Auto-run is **off** by default — press `▶ Run` yourself (chained auto-runs max 3).
- **Screen control (🖥️, optional)**: lets the AI ask for `[SCREENSHOT]` and click/type with `xdotool`/`wmctrl`. Off means the ~130-token prompt stays untouched.
- **Attachments**: 📎 for photos/files, 📷 to capture the current screen, up to 4 per message.
- **Drawer (1.2.0, fixed in 1.2.1)**: press `▶` next to `✕` in the top bar, or hover the left edge (16 px) and press the `▶` that appears, to hide the bar into a 20 px tab at the right screen edge; press `◀` on the tab to bring it back with input focus restored. Alpha 0.25 → 0.85 on hover, with a clean dark fallback when `-alpha` is unsupported. 1.2.1 fixes the Ubuntu-only `AttributeError: 'Button' object has no attribute 'packed'` that kept the edge arrow hidden. Toggle in ⚙ (on by default).
- **Model-load progress (1.2.0)**: while the first token is pending the status bar shows `Loading model… 65% (4s)` plus a thin gauge. It checks Ollama `/api/ps` to tell “loading” from “preparing”, uses real percentages when the stream reports them, and caps at 95% until the first token, then 100% and streaming.
- **Languages (1.2.0)**: ⚙ → **Language** offers 한국어 / English / 日本語 / 中文 and applies immediately after saving (no restart). The system prompt stays Korean to keep it short; only UI text is translated.
- **Copyable commands (1.2.2)**: each `$ command` line is a read-only text block — drag over it and press `Ctrl+C`, or right-click for copy selection / copy all. Command rows waiting for `▶ Run` are copyable in full too.
- **Copy an answer (1.2.3)**: under every answer, at the right of the bubble, there is a small monochrome copy icon (drawn on a canvas, so it looks the same on any theme; no emoji). One click copies that whole answer — exactly the text the model sent, without the command notes and output shown in between — and the icon flashes a green check. Any text in a bubble can still be drag-selected and copied with `Ctrl+C` or the right-click menu.
- **Tooltips (1.2.2)**: tooltips are tracked globally and hidden on any new tooltip, click, focus loss or drawer collapse, so nothing stays on the desktop; all tooltip strings are translated in the four languages.
- **sudo (1.2.2)**: when a `sudo` command needs a password, a small password window asks for it and hands it over through a temporary `SUDO_ASKPASS` helper (deleted right after, never written to config). `xdotool` and `scrot` are now `Depends` of the .deb, so screen control works right after install.
- **Config**: `~/.config/linux-ai-bar/config.json`, file `0600` / folder `0700`. Keys: `language`, `drawer`, `drawer_tab_width`, `drawer_handle_width`, `drawer_alpha_idle`, `drawer_alpha_hover`, `warmup_load_seconds`, `warmup_ready_seconds`, `width`, `borderless` (default `false`), `history_limit`, `timeout`, `command_timeout`.
- **Tests**: `python3 -m unittest discover -s tests -v` (275 tests, no display needed; the live-Tk smoke test runs when a display and `python3-tk` are available and is skipped otherwise).

---

## 14. 라이선스

MIT © 2026 Jeonghoon Kim — [LICENSE](LICENSE)
