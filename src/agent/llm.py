"""LLM 생성. 기술스택.md「LLM 설정」 그대로."""
import os

import config  # noqa: F401  .env를 먼저 읽어 GOOGLE_API_KEY를 올린다
from langchain_google_genai import ChatGoogleGenerativeAI


def make_llm():
    # temperature=0: 같은 질문에 같은 도구를 고르게 해서 시연을 안정적으로 만든다
    return ChatGoogleGenerativeAI(
        model=os.getenv("LLM_MODEL", "gemini-3.8-flash"),
        temperature=0,
        # 기본은 실패 시 6번 재시도라 한도 초과·네트워크 오류 때 화면이 수십 초 멈춘다. 시연용으로 줄인다
        max_retries=2,
        timeout=30,
    )
