"""에이전트에 넘길 도구 목록. 도구 추가·삭제는 여기만 고친다."""
from tools.medication_tools import check_medication, get_today_medications
from tools.question_tools import save_doctor_question

TOOLS = [get_today_medications, check_medication, save_doctor_question]
# TODO(민영 RAG): rag/search.py의 search_health_docs 추가
# TODO(MCP): mcp_server 도구 중 필요한 것만 골라 추가
