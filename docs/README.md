# docs 폴더 안내

기획·참고 문서 폴더다. **RAG 검색 대상이 아니다.** (RAG 문서는 `rag/docs/`)

| 경로 | 내용 | 커밋 |
|---|---|---|
| `planning/결정사항.md` | 가장 최신 결정의 **입구**: 바뀐 것, 문서 지도, 기획서 고칠 곳, 미결 사항 | O |
| `planning/결정사항/` | 주제별 결정: `기술스택.md`, `파일구조.md`, `ERD.md`, `역할분담.md`, `일정.md` | O |
| `planning/시나리오.md` | 사용자와 하루 시나리오 ⓪~⑨, 시연 순서(7장) | O |
| `planning/기획서.md` | 11/13 기획서. Ollama/qwen3 내용은 이전 결정이라 결정사항.md가 우선 | O |
| `requirements.md` | 안내서(13_기말팀프로젝트_안내.pdf) 체크리스트: 필수 요소·제출물·배점·감점 | O |
| `reference/` | **강의 자료 요약(팀이 공유하는 기준).** 파일마다 출처 PDF와 쪽·단계 번호를 적는다 | O |
| `test-log.md` | 테스트 기록(입력 / 기대 / 실제 호출 / 결과 / 고친 방법) → 보고서 "테스트와 개선" | O |
| `ai-usage-log.md` | AI 활용 장면 기록 → AI 활용 보고서(5장면 이상) | O |
| `presentation/발표자료.md` | 발표자료(PPT) 슬라이드별 내용. 기능을 완성할 때마다 `/ppt-update`로 채우고, 코드 완성 후 Claude Design으로 PPT를 만든다 | O |
| `ppt/` | 발표 양식 예시 PDF(`발표 포스터 예시_2026_2.pdf`, 12장). 양식 원본이라 커밋하지 않는다 | **X (.gitignore)** |
| `lectures/` | 강의 PDF 원본(선택적인 로컬 보관용). 저작권·용량 때문에 커밋하지 않는다 | **X (.gitignore)** |

## 우선순위

`결정사항.md`(+ `결정사항/` 폴더) > `시나리오.md` > `기획서.md`

## 강의 자료: 요약 md가 기준, PDF는 선택

팀이 함께 보는 기준은 **`docs/reference/`의 요약 md(커밋됨)** 다. PDF 원본(`docs/lectures/`)은 저작권·용량 때문에 커밋하지 않고, 정확한 원문이 필요할 때만 각자 로컬에서 연다. 요약에는 출처 PDF와 쪽·단계 번호가 적혀 있어 원본을 쉽게 찾을 수 있다. Claude도 요약을 먼저 읽고, 부족할 때만 PDF를 연다.

| 요약 파일 | 출처 PDF | 용도 |
|---|---|---|
| `function-calling.md` | ch03_function_calling_code_points | **`run_agent`·`@tool`·승인·Gradio 코드 구조(14~17단계)** — 가장 자주 본다 |
| `rag.md` | 02장_RAG_주요코드 + RAG_Pipeline_Deconstructed | **RAG 저장소 만들기·`query_rag`·임계값** — 가장 자주 본다 |
| `react-fc-theory.md` | 03장_ReAct와 펑션콜링_이론편 | 원리·안전장치·보안(권한은 코드로, 승인) |
| `fc-code-reading.md` | ch03_code_reading_276 | 수업 노트북 셀별 구조 지도(발표 때 "어디를 바꿨나") |
| `fc-part2.md` | ch03_2부_function_calling | 손으로 한 바퀴(요청서 → 실행 → tool 메시지) |
| `fc-concepts.md` | 3장_개념훑어보기_재구성_30장 | 개념 한 장 요약·퀴즈 |
| `rag-lecture.md` | 02장_RAG_강의자료_4주차 | RAG 개념·로더·청킹·점수 읽기 |
| `rag-exercises.md` | 02장_RAG 전반_응용문제 1,2,3 | k 조절·점수 기준선·내 문서로 교체 |
| `langgraph.md` | 04장_랭그래프_코드설명 + 개념이해_LangGraph | **State·Node·Edge, 체크포인트·`interrupt`, 플로우 A·B 적용점** |
| `mcp.md` | 작성 가이드_MCP 대피소 안내 앱 + 실습 노트북 | **MCP 서버 4조각·쓰는 쪽 3조각, `get_tools`, 권한은 코드로** |
| `crewai.md` | 작성 가이드_CrewAI 리뷰 답글 도우미 | 쓰지 않음. "왜 LangGraph인가" 비교용(짧게) |
| `agent-basics.md` | 01_AI에이전트 | 에이전트 정의·자율성 6단계·보고서 "기술 선택 이유" |
| `week3-first-code.md` | 생성형AI활용프로그래밍(정답공개포함) | 임베딩·유사도·기준선, UTF-8/한글 깨짐, 오류 읽는 법 |

### 새 강의 자료(예: LangGraph, MCP)가 생기면
1. 필요한 부분을 읽고 `docs/reference/<주제>.md`(예: `langgraph.md`, `mcp.md`)로 요약한다.
   - 맨 위에 **출처 PDF 이름과 쪽·단계 번호**를 적는다.
   - 코드는 핵심 부분만 짧게, 마지막에 "우리 프로젝트에 적용할 점"을 쓴다. 원문을 길게 옮기지 않는다(저작권).
2. 위 표와 `CLAUDE.md`의 "무엇을 언제 읽나" 표에 한 줄을 추가한다.
3. **요약 md를 커밋**한다. PDF 자체는 커밋하지 않으므로, 원본이 필요하면 각자 `docs/lectures/`에 넣는다.
4. 시험·과제의 **문제·정답 원문은 요약에 옮기지 않는다**(개념만).

## 문서 쓰는 규칙

- 한국어로 쓴다. 가상 데이터만 쓰고 실명·연락처, API 키, 웹훅 URL은 쓰지 않는다.
- 결정이 바뀌면 `결정사항/`의 해당 주제 파일을 고치고, 큰 변경은 입구 `결정사항.md`「이번에 바뀐 것」에도 한 줄 적는다. 다른 문서와 다르면 결정 문서가 맞다.
