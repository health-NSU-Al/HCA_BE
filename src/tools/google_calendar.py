# 파일: tools/google_calendar.py
# 설명: 구글 공식 캘린더 MCP 서버에 병원 일정을 등록한다 (시나리오 ⓪)
# 하는 일: OAuth 토큰을 읽어 create_event 호출. 처음 한 번 로그인: python src/tools/google_calendar.py
"""LLM에는 노출하지 않는다. 사용자가 [등록]을 누른 뒤 calendar_tools의 코드만 부른다."""
import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from langchain_mcp_adapters.client import MultiServerMCPClient

MCP_URL = "https://calendarmcp.googleapis.com/mcp/v1"
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]  # 일정 권한만
SECRETS_DIR = Path(__file__).resolve().parents[2] / "secrets"  # .gitignore 대상
CLIENT_FILE = SECRETS_DIR / "google_client.json"  # GCP에서 받은 데스크톱 OAuth 클라이언트
TOKEN_FILE = SECRETS_DIR / "google_token.json"  # 로그인하면 생긴다
TIMEOUT_SEC = 15  # 시연 중 구글이 느려도 화면이 오래 멈추지 않게


def is_configured() -> bool:
    return TOKEN_FILE.exists()


def _access_token() -> str:
    # 앱 안에서는 브라우저를 열지 않는다. 저장된 토큰을 쓰고 만료됐으면 갱신만 한다
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if not creds.valid:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds.token


async def _create_event(args: dict) -> None:
    client = MultiServerMCPClient({"gcal": {
        "url": MCP_URL, "transport": "streamable_http",
        "headers": {"Authorization": f"Bearer {_access_token()}"}}})
    tools = {t.name: t for t in await client.get_tools()}
    await tools["create_event"].ainvoke(args)  # 서버가 오류를 주면 예외가 난다


def create_event(summary: str, start: datetime) -> None:
    """1시간짜리 일정을 기본 캘린더에 만든다. 알림은 .ics와 같게 전날 19:00, 1시간 전. 실패하면 예외."""
    evening_before = (start - timedelta(days=1)).replace(hour=19, minute=0)
    args = {
        "summary": summary,
        "startTime": start.isoformat(),
        "endTime": (start + timedelta(hours=1)).isoformat(),
        "timeZone": "Asia/Seoul",
        "overrideReminders": [
            {"method": "popup", "minutes": int((start - evening_before).total_seconds() // 60)},
            {"method": "popup", "minutes": 60},
        ],
    }
    asyncio.run(asyncio.wait_for(_create_event(args), TIMEOUT_SEC))


def login() -> None:
    """브라우저로 한 번 로그인해 토큰을 저장한다."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES).run_local_server(port=0)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    print("로그인 완료. 토큰을 secrets/에 저장했어요.")


if __name__ == "__main__":
    login()
