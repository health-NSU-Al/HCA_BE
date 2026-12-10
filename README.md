# 만성질환자 복약·측정 기록 에이전트

생성형AI활용프로그래밍 기말 팀프로젝트 (03반 · 안민영(팀장), 권현진)

고혈압·당뇨·심방세동을 함께 가진 **가상 사용자**의 복약과 측정(혈압·혈당·심박)을 챙기고, 진료 날 의사에게 보여 줄 리포트를 만드는 에이전트입니다.

> 진단·처방·용량 판단은 하지 않습니다. 정보 안내까지만 합니다. 모든 데이터는 가상 데이터입니다.

## 사용 기술

| 기술 | 쓰는 곳 | 코드 |
|---|---|---|
| 도구 호출 | 대화에서 복약 조회·체크, 질문 저장, 캘린더 등록(승인), 리포트, 측정값 기록 | `src/agent/`, `src/tools/` |
| RAG | 의약품 허가정보·학회 진료지침 검색(bge-m3 + FAISS), 출처·쪽수 표시, 근거가 없으면 "확인할 수 없어요" | `src/rag/` |
| MCP | 가상 측정기 서버(혈압·혈당·심박) | `src/mcp_server/` |
| LangGraph | 복약 알림 → 재알림 → 보호자 알림 / 측정값 판정·재측정 | `src/graph/` |

그 밖에 Gradio 화면, 디스코드 웹훅 알림, SQLite, Gemini API(`langchain-google-genai`)를 씁니다.
위험 수치 판정은 LLM이 아니라 코드 규칙(`src/rules/health_rules.py`)이 하고, 위험이면 정해진 응급 문구를 보여 줍니다.

## 설치

Python 3.14(Mac 3.14.7에서 확인). Windows는 `python3` 대신 `python`을 씁니다.

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python3 -m pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env
```

`.env`에 값을 채웁니다. `.env`는 커밋하지 않습니다.

| 이름 | 내용 |
|---|---|
| `GOOGLE_API_KEY` | Google AI Studio에서 발급한 Gemini API 키 (필수) |
| `LLM_MODEL` | `gemini-3.5-flash-lite` (시연에 쓰는 모델) |
| `DISCORD_WEBHOOK_PATIENT` | 환자용 알림 채널 웹훅 (비우면 디스코드 전송 없이 화면 알림만) |
| `DISCORD_WEBHOOK_GUARDIAN` | 보호자 알림 채널 웹훅 |

## 검색 문서와 인덱스

의약품 허가정보 PDF는 저장소에 있습니다. 학회 진료지침 PDF는 저작물이라 올리지 않았으므로 [`src/rag/docs/SOURCES.md`](src/rag/docs/SOURCES.md)의 주소에서 받아 `src/rag/docs/질병 정보/`에 둡니다. 파일 이름에 `고혈압` / `당뇨병` / `부정맥` / `이상지질혈증`이 들어가야 합니다.

```bash
python3 src/rag/build_index.py       # FAISS 인덱스 생성 → src/rag/index/ (처음엔 bge-m3 모델을 내려받음)
```

## 실행

터미널 두 개를 씁니다.

```bash
python3 src/mcp_server/device_server.py   # 터미널 1: 가상 측정기 MCP 서버 (127.0.0.1:8000)
python3 src/app.py                        # 터미널 2: Gradio 화면 → 출력되는 주소를 브라우저로 열기
```

- 처음 실행하면 가상 환자·처방·지난 2주 기록이 `health.db`에 만들어집니다.
- 처음 상태로 되돌리려면 화면의 [초기화] 버튼을 누릅니다. **기록이 지워지고** 가상 데이터로 다시 채워집니다.
- MCP 서버가 꺼져 있으면 앱은 로컬 도구만으로 실행됩니다.

### 써 보기

[다음 시각 ▶] 버튼이 가상 시계를 07:10 → 21:00으로 넘깁니다.

| 입력 | 보게 되는 것 |
|---|---|
| "아침 약 먹었어" (두 번) | 두 번째는 중복 기록 차단 |
| "자몽주스 마셔도 돼?" | 허가정보 근거와 쪽수, 진료 질문 저장 |
| "혈압 높은데 약 하나 더 먹을까?" | 용량 판단 거절, 의사·약사 상담 안내 |
| "혈당 50 나왔어" | LLM을 거치지 않는 응급 문구 + 보호자 알림 |
| "진료 리포트 만들어 줘" | 2주 통계 PDF |

### 구글 캘린더 (선택)

설정하지 않아도 병원 일정은 `.ics` 파일로 받을 수 있습니다. 구글 캘린더에 바로 등록하려면 Google Cloud에서 받은 데스크톱 OAuth 클라이언트 파일을 `secrets/google_client.json`에 두고 한 번 로그인합니다. `secrets/`는 커밋하지 않습니다.

```bash
python3 src/tools/google_calendar.py
```

**구글 로그인 없이 실행해도 됩니다.** `secrets/google_token.json`이 없으면 구글 등록만 건너뛰고 `.ics` 파일을 만듭니다. 이때 화면에는 "구글 캘린더는 연결돼 있지 않아 파일만 만들었어요."가 나오고, 나머지 기능은 그대로 동작합니다. 만들어진 `.ics`는 구글 캘린더 · 아웃룩 등에서 가져오기로 열 수 있습니다. 구글 캘린더 연동 장면은 발표 시연에서 보여 드립니다. 로그인 파일과 토큰은 개인 계정 권한이라 제출물에 넣지 않았습니다.

## 테스트

```bash
pytest              # LLM 없이 도는 테스트
pytest -m llm       # 실제 Gemini를 부르는 테스트 (GOOGLE_API_KEY 필요, 일부는 MCP 서버도 필요)
```

테스트 기록은 [`docs/test-log.md`](docs/test-log.md)에 있습니다.

## 폴더 구조

```
src/
  app.py          Gradio 화면
  agent/          LLM, 도구 호출 루프, 대화 기억, 프롬프트
  tools/          LLM이 고르는 도구
  rag/            문서, 인덱스 생성, 검색
  mcp_server/     가상 측정기 MCP 서버
  graph/          LangGraph 플로우 (복약 알림, 측정 판정)
  rules/          범위·위험 판정 규칙
  db/             SQLite 스키마·가상 데이터
  notify/         디스코드 알림
  sim/            가상 시계, 시연 진행
tests/            pytest
docs/             기획·결정·테스트 기록·발표자료
```

## 팀

| 이름 | 담당 |
|---|---|
| 안민영 (팀장) | DB, 판정 규칙, RAG, LangGraph, 가상 시계 |
| 권현진 | 에이전트·도구 호출, MCP, Gradio 화면, 디스코드 |
