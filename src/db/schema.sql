-- 테이블 설계 기준: docs/planning/결정사항/ERD.md (컬럼을 바꾸면 문서를 먼저 고치고 팀원에게 알린다)
-- SQLite에는 날짜·참거짓 타입이 없어 날짜는 TEXT("YYYY-MM-DD HH:MM:SS"), 참거짓은 INTEGER(0/1)로 둔다.

CREATE TABLE IF NOT EXISTS patient (
    id         INTEGER PRIMARY KEY,
    alias      TEXT NOT NULL,
    birth_year INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS medication (
    id         INTEGER PRIMARY KEY,
    patient_id INTEGER NOT NULL REFERENCES patient(id),
    ingredient TEXT NOT NULL,
    purpose    TEXT NOT NULL,
    slot       TEXT NOT NULL CHECK (slot IN ('morning', 'evening')),
    rag_doc    TEXT
);

CREATE TABLE IF NOT EXISTS dose_log (
    id             INTEGER PRIMARY KEY,
    patient_id     INTEGER NOT NULL REFERENCES patient(id),
    dose_date      TEXT NOT NULL,
    slot           TEXT NOT NULL CHECK (slot IN ('morning', 'evening')),
    status         TEXT NOT NULL CHECK (status IN ('taken', 'late', 'missed')),
    checked_at     TEXT NOT NULL,
    no_reply_count INTEGER NOT NULL DEFAULT 0,
    -- 같은 날 같은 시간대는 한 줄만 (⑤ 중복 복용 방지)
    UNIQUE (patient_id, dose_date, slot)
);

CREATE TABLE IF NOT EXISTS measurement (
    id          INTEGER PRIMARY KEY,
    patient_id  INTEGER NOT NULL REFERENCES patient(id),
    kind        TEXT NOT NULL CHECK (kind IN ('bp', 'glucose', 'hr')),
    systolic    INTEGER,
    diastolic   INTEGER,
    glucose     INTEGER,
    pulse       INTEGER,
    measured_at TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('device', 'manual')),
    judgement   TEXT CHECK (judgement IN ('normal', 'out', 'suspect', 'danger')),
    retake_of   INTEGER REFERENCES measurement(id)
);

CREATE TABLE IF NOT EXISTS rhythm_event (
    id          INTEGER PRIMARY KEY,
    patient_id  INTEGER NOT NULL REFERENCES patient(id),
    occurred_at TEXT NOT NULL,
    heart_rate  INTEGER,
    note        TEXT
);

CREATE TABLE IF NOT EXISTS appointment (
    id         INTEGER PRIMARY KEY,
    patient_id INTEGER NOT NULL REFERENCES patient(id),
    title      TEXT NOT NULL,
    start_at   TEXT NOT NULL,
    reminders  TEXT,
    ics_path   TEXT,
    approved   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS doctor_question (
    id             INTEGER PRIMARY KEY,
    patient_id     INTEGER NOT NULL REFERENCES patient(id),
    appointment_id INTEGER REFERENCES appointment(id),
    question       TEXT NOT NULL,
    scene          TEXT,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notification_log (
    id         INTEGER PRIMARY KEY,
    patient_id INTEGER NOT NULL REFERENCES patient(id),
    channel    TEXT NOT NULL CHECK (channel IN ('gradio', 'patient', 'guardian')),
    kind       TEXT NOT NULL CHECK (kind IN ('reminder', 'retry', 'guardian', 'emergency')),
    sent_at    TEXT NOT NULL,
    success    INTEGER NOT NULL,
    error      TEXT
);
