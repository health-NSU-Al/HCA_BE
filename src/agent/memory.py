"""대화 기억. 수업 3장 15-2단계 Conversation (최근 12개)."""
from langchain_core.messages import HumanMessage

from agent.run_agent import run_agent


def trim_history(messages, keep=12):
    """system을 뺀 최근 keep개만 남기고, 맨 앞이 사용자 메시지가 되게 자른다."""
    recent = messages[-keep:]
    # 자른 자리가 도구 요청·결과 중간이면 짝 잃은 ToolMessage가 맨 앞에 와서 Gemini가 거절한다
    while recent and not isinstance(recent[0], HumanMessage):
        recent = recent[1:]
    return recent


class Conversation:
    def __init__(self, keep=12):  # 12개 ≈ 6턴. 크면 느리고 작으면 "그 약"을 잊는다
        self.history, self.keep = [], keep

    async def process(self, question, tool_list, approve_fn):
        answer, messages, log = await run_agent(question, self.history, tool_list, approve_fn)
        self.history = trim_history(messages[1:], self.keep)  # [0]은 system
        return answer, log

    def clear(self):
        self.history = []
