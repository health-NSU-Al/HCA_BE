"""설정: .env 로드와 서버만 아는 값."""
from dotenv import load_dotenv

load_dotenv()  # GOOGLE_API_KEY, LLM_MODEL, 디스코드 웹훅을 환경변수로 올린다

# 환자 ID는 서버만 안다. 도구 인자로 받지 않으므로 모델이 다른 환자를 고를 칸이 없다.
PATIENT_ID = 1

# RAG 검색 점수(bge-m3 코사인)가 이보다 낮으면 "확인할 수 없어요"로 답한다.
# 우리 문서로 측정: 무관한 질문 최대 0.52, 문서에 있는 질문은 대부분 0.59 이상 (docs/test-log.md)
RAG_THRESHOLD = 0.55
