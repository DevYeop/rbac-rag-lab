-- 다른 앱과 섞이지 않게 rbac_lab 스키마에만 만든다. 모든 SQL에 스키마 이름을 붙인다.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS rbac_lab;

CREATE TABLE IF NOT EXISTS rbac_lab.app_users (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    -- 이 사람의 현재 권한
    role          text NOT NULL CHECK (role IN ('public', 'staff', 'admin'))
);

CREATE TABLE IF NOT EXISTS rbac_lab.documents (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title      text NOT NULL UNIQUE,
    version    integer NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rbac_lab.chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES rbac_lab.documents(id) ON DELETE CASCADE,
    -- 이 청크를 보는 데 필요한 권한
    level       text NOT NULL CHECK (level IN ('public', 'staff', 'admin')),
    position    integer NOT NULL,          -- 문서 안에서 몇 번째 조각인지
    heading     text NOT NULL,             -- 조각의 소제목
    content     text NOT NULL,
    embedding   vector(1536),              -- 키가 없으면 비어 있다
    UNIQUE (document_id, position)
);

CREATE TABLE IF NOT EXISTS rbac_lab.chats (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    bigint NOT NULL REFERENCES rbac_lab.app_users(id) ON DELETE CASCADE,
    title      text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 청크 원문을 복사하지 않고 ID만 남긴다. 다시 볼 때 이 ID로 권한을 검사한다.
CREATE TABLE IF NOT EXISTS rbac_lab.messages (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id     bigint NOT NULL REFERENCES rbac_lab.chats(id) ON DELETE CASCADE,
    question    text NOT NULL,
    answer      text NOT NULL,
    chunk_ids   bigint[] NOT NULL,
    search_mode text NOT NULL,
    answer_mode text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
