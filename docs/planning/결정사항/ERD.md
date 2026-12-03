# ERD · 테이블 설계

- 상위 문서: [`../결정사항.md`](../결정사항.md) (결정 문서 입구)
- 정리일: 2026-11-20 (원래 결정사항.md 6장), 2026-12-03 분리
- 구현 파일: `db/schema.sql`, `db/database.py`, `db/seed_fake_data.py` (민영)
- **컬럼을 바꿀 때는 반드시 서로 알린다.** 바꾸면 이 문서를 먼저 고친다.

---

## 1. ERD

```mermaid
erDiagram
  PATIENT ||--o{ MEDICATION : "처방"
  PATIENT ||--o{ DOSE_LOG : "복약 기록"
  PATIENT ||--o{ MEASUREMENT : "측정(MCP)"
  PATIENT ||--o{ RHYTHM_EVENT : "워치 이벤트(MCP)"
  PATIENT ||--o{ APPOINTMENT : "진료 예약"
  PATIENT ||--o{ DOCTOR_QUESTION : "물어볼 질문"
  APPOINTMENT |o--o{ DOCTOR_QUESTION : "진료 때 묻기"
  PATIENT ||--o{ NOTIFICATION_LOG : "알림 이력"
  PATIENT {
    int id PK
    string alias
    int birth_year
  }
  MEDICATION {
    int id PK
    int patient_id FK
    string ingredient
    string purpose
    string slot "morning / evening"
    string rag_doc
  }
  DOSE_LOG {
    int id PK
    int patient_id FK
    date dose_date
    string slot
    string status "taken / late / missed"
    datetime checked_at
    int no_reply_count
  }
  MEASUREMENT {
    int id PK
    int patient_id FK
    string kind "bp / glucose / hr"
    int systolic
    int diastolic
    int glucose
    int pulse
    datetime measured_at
    string source "device / manual"
    string judgement "normal / out / suspect / danger"
    int retake_of FK
  }
  RHYTHM_EVENT {
    int id PK
    int patient_id FK
    datetime occurred_at
    int heart_rate
    string note
  }
  APPOINTMENT {
    int id PK
    int patient_id FK
    string title "병원 진료"
    datetime start_at
    string reminders
    string ics_path
    boolean approved
  }
  DOCTOR_QUESTION {
    int id PK
    int patient_id FK
    int appointment_id FK
    string question
    string scene
    datetime created_at
  }
  NOTIFICATION_LOG {
    int id PK
    int patient_id FK
    string channel "gradio / patient / guardian"
    string kind "reminder / retry / guardian / emergency"
    datetime sent_at
    boolean success
    string error
  }
```

## 2. 설계 포인트

- `DOSE_LOG`에 `UNIQUE(patient_id, dose_date, slot)` → 같은 시간대 약을 두 번 기록할 수 없음 (⑤ 중복 복용 방지)
- 복약은 약 단위가 아니라 시간대 단위로 기록 ("먹었어" 한마디로 아침 3종 체크)
- `MEASUREMENT.retake_of` → 재측정이 원래 측정을 가리킴, 리포트 통계에서 오류 의심 값 제외
- `MEASUREMENT`, `RHYTHM_EVENT`는 MCP 서버만 쓰고 읽는다 (기기 서버 교체 가능 구조)
- 환자 ID는 도구 인자에 없음. `config.PATIENT_ID`를 서버에서만 넣는다
- FAISS 인덱스와 LangGraph 체크포인트는 DB에 넣지 않는다

---

## 3. 테이블별 설명

위 ERD와 설계 포인트를 테이블 단위로 풀어 쓴 것이다. "쓰는 곳 / 읽는 곳"은 결정사항의 파일 구조·시나리오에서 정리했다. 타입은 ERD 표기이고, SQLite 실제 타입은 `db/schema.sql`이 기준이다.

### PATIENT — 가상 사용자
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `id` | int PK | 환자 번호. 코드에서는 `config.PATIENT_ID`로만 쓴다 |
| `alias` | string | 별칭(가상). 실명 금지 |
| `birth_year` | int | 출생 연도(가상) |
- 쓰는 곳: `db/seed_fake_data.py` / 읽는 곳: 모든 테이블의 FK

### MEDICATION — 가상 처방 (아침 3종 · 저녁 2종)
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `ingredient` | string | 성분명 (예: 리바록사반) |
| `purpose` | string | 용도 (예: 심방세동 항응고) |
| `slot` | string | `morning` / `evening` |
| `rag_doc` | string | 이 약의 RAG 문서(허가정보) 이름 |
- 쓰는 곳: 시드 / 읽는 곳: `get_today_medications`, `rag/`(출처 연결), 리포트

### DOSE_LOG — 시간대별 복약 기록
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `dose_date` | date | 복약 날짜 (가상 시계 기준) |
| `slot` | string | `morning` / `evening` |
| `status` | string | `taken`(복용) / `late`(늦게 복용) / `missed`(놓침) |
| `checked_at` | datetime | 체크한 시각 |
| `no_reply_count` | int | 알림 무응답 횟수 (플로우 A) |
- 제약: `UNIQUE(patient_id, dose_date, slot)`
- 쓰는 곳: `record_dose()` ← `check_medication`(현진), 플로우 A(`late`/`missed`) / 읽는 곳: `get_dose()`, `get_today_medications`, 리포트(복약률)

### MEASUREMENT — 측정값 (혈압·혈당·심박)
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `kind` | string | `bp` / `glucose` / `hr` |
| `systolic`, `diastolic` | int | 혈압 (kind=bp일 때) |
| `glucose` | int | 혈당 (kind=glucose일 때) |
| `pulse` | int | 맥박 |
| `measured_at` | datetime | 측정 시각 |
| `source` | string | `device`(MCP 가상 측정기) / `manual`(직접 입력) |
| `judgement` | string | `normal` / `out`(범위 밖) / `suspect`(오류 의심) / `danger`(위험) — `judge()` 결과 그대로 |
| `retake_of` | int FK | 재측정이면 원래 측정의 `id` |
- 쓰는 곳: MCP 서버, 플로우 B(판정 저장) / 읽는 곳: MCP 서버, 리포트(오류 의심 값 제외)

### RHYTHM_EVENT — 워치 불규칙 리듬 이벤트 (기록만)
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `occurred_at` | datetime | 발생 시각 |
| `heart_rate` | int | 심박수 |
| `note` | string | 메모 |
- 부정맥 판단은 하지 않는다. 쓰는 곳·읽는 곳: MCP 서버(⑦), 리포트

### APPOINTMENT — 진료 예약
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `title` | string | "병원 진료"까지만. 질환명 금지 |
| `start_at` | datetime | 진료 시각 |
| `reminders` | string | 알림 설정 (전날 저녁, 1시간 전) |
| `ics_path` | string | 만든 `.ics` 파일 경로 (`outputs/`) |
| `approved` | boolean | 사용자 승인 여부 (`NEED_APPROVAL`) |
- 쓰는 곳: `add_calendar_event`(⓪) / 읽는 곳: 리포트 맨 위 일정

### DOCTOR_QUESTION — 진료 때 물어볼 질문
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `appointment_id` | int FK (없어도 됨) | 연결된 진료 예약 |
| `question` | string | 질문 문장 |
| `scene` | string | 어느 장면에서 나온 질문인지 (예: ②, ④) |
| `created_at` | datetime | 저장 시각 |
- 쓰는 곳: `save_doctor_question`(②) / 읽는 곳: 리포트 질문 목록(⑨)

### NOTIFICATION_LOG — 알림 이력
| 컬럼 | 타입 | 뜻 |
|---|---|---|
| `channel` | string | `gradio` / `patient`(#복약알림) / `guardian`(#보호자알림) |
| `kind` | string | `reminder` / `retry` / `guardian` / `emergency` |
| `sent_at` | datetime | 보낸 시각 |
| `success` | boolean | 성공 여부 |
| `error` | string | 실패 이유 (성공이면 비움) |
- 쓰는 곳: `notify/discord_notify.py`(현진) / 읽는 곳: 테스트·발표(실패해도 기록되는지)
