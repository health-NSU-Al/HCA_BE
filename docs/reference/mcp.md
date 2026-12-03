# 참고: MCP — 서버 4조각, 쓰는 쪽 3조각 (수업 MCP 실습)

- 출처 1: `docs/lectures/작성 가이드_MCP 대피소 안내 앱을 바이브 코딩으로 만들기.pdf` (48쪽). 쪽 번호는 PDF 쪽 기준.
  - 2~3쪽 서버·쓰는 쪽 흐름, 4~5쪽 가장 작은 서버·클라이언트, 6쪽 "내 아이디어로 옮기는 다섯 칸", 13~19쪽 Q2·Q3(서버·직접 호출), 21~23쪽 Q4(에이전트), 31쪽 Q7(규칙 문장으로 고치기), 47쪽 실제 결과, 48쪽 받은 코드 점검표
- 출처 2: `docs/lectures/실습_MCP_대피소안내_빈칸채우기_코랩.ipynb` (셀 Q1~Q12). 빈칸 정답은 옮기지 않는다.
- 주의: 수업 예제는 대피소(가상 데이터)·코랩·`qwen2.5:3b` 기준이다. 아래 코드는 **우리 프로젝트용으로 줄인 예시**다.
- 우리 파일: `mcp_server/device_server.py`(서버, 현진), `agent/tool_registry.py`(로컬 + RAG + MCP 도구 합치기, 현진). 설계는 `docs/planning/기획서.md` 10장.

## 한 줄 개념
MCP = 에이전트와 도구·데이터를 잇는 표준("AI 앱을 위한 USB-C", `agent-basics.md`). **도구를 서버 한 곳에 두고, 여러 앱이 주소 하나로 붙어 같은 도구·같은 값을 쓴다.**

## 서버 쪽 4조각 (2쪽, 4쪽)
| 순서 | 코드 | 하는 일 |
|---|---|---|
| ① 서버 만들기 | `mcp = FastMCP("이름", port=8000)` | 이름과 포트 |
| ② 바뀌는 값은 서버에 | 서버 안 변수 하나 (예: `NOW = {...}`) | 계속 바뀌는 값은 서버 한 곳에만. 안 바뀌는 값은 파일에서 읽는다 |
| ③ 도구 등록 | `@mcp.tool()` + `def 도구(인자: 타입) -> str` + 독스트링 | 함수 이름 = 도구 이름, 타입 힌트 = 입력 형식, 독스트링 = 모델이 읽는 설명 |
| ④ 서버 켜기 | `mcp.run(transport="streamable-http")` | 빠뜨리면 다른 프로그램에서 접속 못 함 |

```python
from mcp.server.fastmcp import FastMCP
mcp = FastMCP("device", port=8000)
LATEST = {}                                    # ② 바뀌는 값은 서버에만

@mcp.tool()
def get_blood_pressure() -> str:
    """가장 최근 혈압 측정값을 돌려줍니다."""
    ...                                        # 없으면 예외 대신 문장으로

if __name__ == "__main__":
    mcp.run(transport="streamable-http")       # ④
```
- 도구 규칙(15~16쪽): 없으면 오류 대신 "확인 불가" 문장, 틀린 입력은 문장으로 거절, **도구는 사실을, 판단은 모델이**(전부 돌려주고 고르지 않음), 쓰기 도구 독스트링 첫 낱말에 "누가 쓰는지"(예: "운영자용").

## 쓰는 쪽 3조각 (3쪽, 5쪽)
| 순서 | 코드 | 하는 일 |
|---|---|---|
| ⑤ 붙기 | `streamablehttp_client(URL)` → `ClientSession` → `initialize()` | 주소(포트와 끝의 `/mcp`까지)로 연결, 첫인사 |
| ⑥ 도구 묻기 | `list_tools()` / 에이전트라면 `get_tools()` | 도구 이름·설명 받기 |
| ⑦ 도구 부르기 | `call_tool(이름, 인자)` / 에이전트가 골라 부름 | 결과를 글자로 받음 |

- 쓰는 쪽은 두 종류: **LLM 없이 직접 부르는 프로그램**(운영자 함수·현황판)과 **도구를 골라 부르는 에이전트**.

```python
from langchain_mcp_adapters.client import MultiServerMCPClient
client = MultiServerMCPClient({"device": {"url": URL, "transport": "streamable_http"}})
all_tools = await client.get_tools()
tools = [t for t in all_tools if t.name in ALLOWED]   # 권한은 코드로 고른다
```
- transport 철자: 서버는 `streamable-http`(붙임표), 클라이언트는 `streamable_http`(밑줄)(22쪽).
- **MCP에서 받은 도구는 비동기로만 실행**된다 → `ainvoke` 사용, `invoke`는 오류(23쪽).
- 받은 도구를 전부 에이전트에 넘기지 않는다. **필요한 도구만 코드로 골라** 권한을 지킨다(22쪽, 48쪽 점검표).

## MCP를 쓸지 판단 (6쪽)
"서버에 둘 값(여러 앱이 함께 보는, 바뀌는 값)"이 없거나 붙는 것이 하나뿐이면 **MCP 대신 `@tool` 함수로 충분**하다.

## 실제로 돌려 보니 (31쪽, 47쪽)
- 규칙 문장(시스템 프롬프트)을 고쳐도 모델이 만석인 대피소를 또 안내 → **실패**.
- 도구에서 만석을 걸러 주니 → **통과**.
- 결론: **"틀리면 안 되는 판단은 모델에게 부탁하지 말고 코드가 하게 한다."**

## 받은 코드 점검표 (48쪽 요약)
가져오는 경로(`mcp.server.fastmcp`) / 모델 연결(엉뚱한 API 키·모델 없음) / 비동기(노트북은 `await`, 별도 파일은 `asyncio.run`) / 도구 권한(받은 도구 전부 넘기지 않음) / 없을 때의 답(예외·빈 글자 금지) / 확인 출력 / 길이(한 셀 40줄 이하).

## 우리 프로젝트에 적용할 점
- 가상 측정기 서버 `device_server.py`: 도구 `get_blood_pressure`, `get_glucose`, `get_heart_rate`, `push_reading`. 최근 측정값처럼 **바뀌는 값은 서버에** 둔다(②). 시연에서 가상 시계와 함께 값을 밀어 넣는 것이 `push_reading`.
- **MCP를 쓰는 이유**(발표「기술 선택과 이유」): 측정기는 "여러 곳이 같은 값을 보는" 외부 기기 역할 → 6쪽 기준을 만족. 나중에 실제 기기 API 서버로 바꿔도 에이전트 코드는 그대로.
- `tool_registry.py`에서 `MultiServerMCPClient.get_tools()`로 받은 뒤 **필요한 도구만 골라** 로컬·RAG 도구와 합친다. MCP 도구는 비동기 → 우리 `run_agent`가 async인 이유와 연결.
- 측정값 판정은 MCP 도구가 아니라 `rules/health_rules.py`의 `judge()`(코드)가 한다 → 31·47쪽 교훈과 같은 설계. 발표에서 "프롬프트로 막지 않고 코드로 막았다"의 근거로 쓴다.
- 환자 ID는 도구 인자에 넣지 않는다. 서버가 `config.PATIENT_ID`를 쓴다.
- `MEASUREMENT`·`RHYTHM_EVENT` 테이블은 MCP 서버만 쓰고 읽는다(`docs/planning/결정사항/ERD.md`).
