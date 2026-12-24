"""권한 테스트. 실행: python -m pytest -q

실제 DB의 rbac_lab 스키마에 시험용 계정과 문서를 잠깐 만들고 끝나면 지운다.
OpenAI는 호출하지 않는다.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))

import llm
import search
from app import app
from auth import hasher, jwt_secret
from db import connect

PASSWORD = "test-password-1234"
LEVELS = ("public", "staff", "admin")
VECTOR = [1.0] + [0.0] * 1535


@pytest.fixture
def lab(monkeypatch):
    monkeypatch.setattr(llm, "has_key", lambda: False)
    tag = "zz" + uuid4().hex[:10]  # 시험 문서에만 있는 단어
    with connect() as conn, TestClient(app) as client:
        users, docs, chunks, headers = {}, {}, {}, {}
        try:
            for level in LEVELS:
                users[level] = conn.execute(
                    """INSERT INTO rbac_lab.app_users (username, password_hash, role)
                       VALUES (%s, %s, %s) RETURNING id""",
                    (f"{tag}-{level}", hasher.hash(PASSWORD), level),
                ).fetchone()["id"]
                docs[level] = conn.execute(
                    "INSERT INTO rbac_lab.documents (title, version) VALUES (%s, 1) RETURNING id",
                    (f"{tag} {level}",),
                ).fetchone()["id"]
                chunks[level] = conn.execute(
                    """INSERT INTO rbac_lab.chunks
                           (document_id, level, position, heading, content, embedding)
                       VALUES (%s, %s, 1, %s, %s, %s::vector) RETURNING id""",
                    (docs[level], level, tag, f"{level} 전용 내용", str(VECTOR)),
                ).fetchone()["id"]
                token = client.post(
                    "/api/login", json={"username": f"{tag}-{level}", "password": PASSWORD}
                ).json()["token"]
                headers[level] = {"Authorization": f"Bearer {token}"}
            yield SimpleNamespace(
                conn=conn, client=client, tag=tag, users=users, docs=docs, chunks=chunks, headers=headers
            )
        finally:
            conn.execute(
                "DELETE FROM rbac_lab.app_users WHERE id = ANY(%s)", (list(users.values()),)
            )
            conn.execute(
                "DELETE FROM rbac_lab.documents WHERE id = ANY(%s)", (list(docs.values()),)
            )


def ask(lab, who):
    response = lab.client.post("/api/ask", headers=lab.headers[who], json={"question": lab.tag})
    assert response.status_code == 200
    return response.json()


def change_role(lab, who, role):
    response = lab.client.patch(
        f"/api/admin/users/{lab.users[who]}", headers=lab.headers["admin"], json={"role": role}
    )
    assert response.status_code == 200


SEES = [
    ("public", {"public"}),
    ("staff", {"public", "staff"}),
    ("admin", {"public", "staff", "admin"}),
]


@pytest.mark.parametrize("who, expected", SEES)
def test_keyword_search_by_role(lab, who, expected):
    assert {s["level"] for s in ask(lab, who)["sources"]} == expected


@pytest.mark.parametrize("who, expected", SEES)
def test_vector_search_by_role(lab, who, expected):
    found = search.search_by_vector(lab.conn, VECTOR, lab.users[who])
    assert {c["level"] for c in found if c["id"] in lab.chunks.values()} == expected


def test_llm_receives_only_readable_chunks(lab, monkeypatch):
    received = []
    monkeypatch.setattr(llm, "answer", lambda q, chunks: (received.extend(chunks), ("답", "llm"))[1])
    ask(lab, "public")
    assert [c["level"] for c in received] == ["public"]


def test_demotion_applies_to_same_token(lab):
    old = ask(lab, "staff")
    link = f"/api/chunks/{lab.chunks['staff']}"
    assert lab.client.get(link, headers=lab.headers["staff"]).status_code == 200

    change_role(lab, "staff", "public")

    me = lab.client.get("/api/me", headers=lab.headers["staff"]).json()
    assert (me["token_role"], me["db_role"]) == ("staff", "public")
    assert {s["level"] for s in ask(lab, "staff")["sources"]} == {"public"}
    assert lab.client.get(link, headers=lab.headers["staff"]).status_code == 404

    history = lab.client.get(f"/api/chats/{old['chat_id']}", headers=lab.headers["staff"])
    assert history.json()[0]["hidden"] is True
    assert history.json()[0]["answer"] is None
    assert history.json()[0]["sources"] == []
    assert "staff 전용 내용" not in history.text


def test_document_level_change_blocks_citation(lab):
    old = ask(lab, "public")
    response = lab.client.patch(
        f"/api/admin/documents/{lab.docs['public']}",
        headers=lab.headers["admin"],
        json={"level": "admin"},
    )
    assert response.status_code == 200
    link = f"/api/chunks/{lab.chunks['public']}"
    assert lab.client.get(link, headers=lab.headers["public"]).status_code == 404
    history = lab.client.get(f"/api/chats/{old['chat_id']}", headers=lab.headers["public"]).json()
    assert history[0]["hidden"] is True


def test_role_change_during_answer_hides_it(lab, monkeypatch):
    def slow_answer(question, chunks):
        change_role(lab, "staff", "public")
        return "staff 전용 내용", "llm"

    monkeypatch.setattr(llm, "answer", slow_answer)
    message = ask(lab, "staff")
    assert message["hidden"] is True and message["answer"] is None


def test_forbidden_and_missing_chunk_look_the_same(lab):
    forbidden = lab.client.get(f"/api/chunks/{lab.chunks['admin']}", headers=lab.headers["public"])
    missing = lab.client.get("/api/chunks/999999999", headers=lab.headers["public"])
    assert forbidden.status_code == missing.status_code == 404
    assert forbidden.json() == missing.json()


def test_other_users_chat_is_blocked(lab):
    chat_id = ask(lab, "staff")["chat_id"]
    # 관리자라도 남의 대화는 볼 수 없다.
    for who in ("public", "admin"):
        read = lab.client.get(f"/api/chats/{chat_id}", headers=lab.headers[who])
        write = lab.client.post(
            "/api/ask", headers=lab.headers[who], json={"question": lab.tag, "chat_id": chat_id}
        )
        assert read.status_code == write.status_code == 404
        assert chat_id not in [c["id"] for c in lab.client.get("/api/chats", headers=lab.headers[who]).json()]


def test_bad_tokens_are_rejected(lab):
    now = datetime.now(timezone.utc)
    good = {"sub": str(lab.users["admin"]), "role": "admin", "exp": now + timedelta(hours=1)}
    tokens = {
        "만료": jwt.encode({**good, "exp": now - timedelta(seconds=1)}, jwt_secret(), "HS256"),
        "다른 키로 서명": jwt.encode(good, "x" * 40, "HS256"),
        "서명 없음": jwt.encode(good, None, "none"),
        "만료 시각 없음": jwt.encode({"sub": good["sub"]}, jwt_secret(), "HS256"),
        "빈 토큰": "",
    }
    for name, token in tokens.items():
        response = lab.client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, name


def test_login_and_admin_rules(lab):
    wrong = {"username": f"{lab.tag}-staff", "password": "wrong"}
    nobody = {"username": f"{lab.tag}-nobody", "password": "wrong"}
    answers = [lab.client.post("/api/login", json=body) for body in (wrong, nobody)]
    assert [a.status_code for a in answers] == [401, 401]
    assert answers[0].json() == answers[1].json()

    url = f"/api/admin/users/{lab.users['staff']}"
    assert lab.client.patch(url, headers=lab.headers["staff"], json={"role": "admin"}).status_code == 403
    own = f"/api/admin/users/{lab.users['admin']}"
    assert lab.client.patch(own, headers=lab.headers["admin"], json={"role": "public"}).status_code == 400
