"""에이전트 루프. 수업 3장 15-1단계 구조 그대로 (function-calling.md)."""
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from agent.llm import make_llm
from agent.prompts import build_system_prompt

# 되돌리기 어려운 외부 반영 도구. 실행 직전에 사람에게 묻는다 (이슈 #6에서 도구 추가)
NEED_APPROVAL = {"add_calendar_event"}


async def run_agent(question, history, tool_list, approve_fn, max_iters=5):
    """질문 하나를 끝까지 처리한다. 반환: (최종 답, 전체 메시지, 도구 로그)"""
    tmap = {t.name: t for t in tool_list}
    llm_with_tools = make_llm().bind_tools(tool_list)
    # 모델에게 기억은 없다. 리스트를 통째로 넘겨서 기억처럼 보일 뿐이다.
    messages = [SystemMessage(build_system_prompt())] + history + [HumanMessage(question)]
    log = []
    for _ in range(max_iters):  # 무한 루프·요금 폭발 방지
        ai = await llm_with_tools.ainvoke(messages)
        messages.append(ai)  # 요청을 실행보다 먼저 기록해야 ToolMessage와 짝이 맞는다
        if not ai.tool_calls:  # 요청이 없으면 그 글이 최종 답
            return ai.text, messages, log
        for c in ai.tool_calls:
            # 네 갈래 모두 '문장'으로 돌려줘서 모델이 다음 바퀴에 스스로 고치게 한다
            if c["name"] not in tmap:
                result = f"[에러] 없는 도구입니다. 사용 가능: {list(tmap)}"
            elif c["name"] in NEED_APPROVAL and not approve_fn(c):
                result = "[거절] 사용자가 승인하지 않았습니다."
            else:
                try:
                    result = await tmap[c["name"]].ainvoke(c["args"])
                except Exception as e:
                    result = f"[도구 실행 오류] {e}. 인자 형식을 확인하세요."
            log.append({"tool": c["name"], "args": c["args"], "result": str(result)})
            messages.append(ToolMessage(str(result), tool_call_id=c["id"]))
    return "[중단] 반복 한도를 넘었어요.", messages, log
