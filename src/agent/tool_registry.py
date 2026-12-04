"""에이전트에 넘길 도구 목록. 도구 추가·삭제는 여기만 고친다."""
import os

from langchain_mcp_adapters.client import MultiServerMCPClient

from rag.search import search_health_docs
from tools.medication_tools import check_medication, get_today_medications
from tools.calendar_tools import add_calendar_event
from tools.report_tools import make_report
from tools.question_tools import save_doctor_question
from tools.measurement_tools import record_measurement

TOOLS = [get_today_medications, check_medication, save_doctor_question, add_calendar_event, make_report, search_health_docs,
         record_measurement]  # 로컬 도구

MCP_URL = os.getenv("MCP_DEVICE_URL", "http://127.0.0.1:8000/mcp")
# 서버가 주는 도구를 전부 넘기지 않고 조회 도구만 고른다. push_reading(쓰기)은 LLM이 부를 수 없다
MCP_ALLOWED = {"get_blood_pressure", "get_glucose", "get_heart_rate"}


async def load_tools() -> list:
    """로컬 도구 + MCP 측정기 조회 도구. 서버가 꺼져 있으면 로컬 도구만으로 계속한다(시연 안정성)."""
    try:
        client = MultiServerMCPClient({"device": {"url": MCP_URL, "transport": "streamable_http"}})
        mcp_tools = await client.get_tools()
    except Exception as e:
        print(f"[MCP] 측정기 서버에 연결하지 못해 로컬 도구만 씁니다 ({type(e).__name__})")
        return list(TOOLS)
    return TOOLS + [t for t in mcp_tools if t.name in MCP_ALLOWED]
