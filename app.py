"""API 서버. 실행: python -m uvicorn app:app --host 127.0.0.1 --port 8600"""
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import llm
import search
from auth import admin_user, check_password, current_user, make_token
from db import get_conn

app = FastAPI(title="권한별 청크 조회 RAG")
INDEX = Path(__file__).parent / "static" / "index.html"
Level = Literal["public", "staff", "admin"]


class LoginIn(BaseModel):
    username: str = Field(max_length=50)
    password: str = Field(max_length=200)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    chat_id: int | None = None


class RoleIn(BaseModel):
    role: Level


class LevelIn(BaseModel):
    level: Level


@app.get("/")
def index():
    return FileResponse(INDEX, headers={"Cache-Control": "no-cache"})


# ---------- 로그인 ----------

@app.post("/api/login")
def login(body: LoginIn, conn=Depends(get_conn)):
    user = check_password(conn, body.username, body.password)
    if user is None:
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않습니다.")
    return {"token": make_token(user)}


@app.get("/api/me")
def me(user=Depends(current_user), conn=Depends(get_conn)):
    return {
        "username": user["username"],
        "db_role": user["role"],
        "token_role": user["token_role"],
        "token_exp": user["token_exp"],
        "vector_search": search.embeddings_ready(conn),
        "llm": llm.has_key(),
    }


# ---------- 질문과 대화 ----------

def show_message(conn, message, user_id):
    """지금 권한으로 근거를 다시 읽는다. 하나라도 못 읽으면 답변 본문까지 가린다."""
    chunks = search.read_chunks(conn, message["chunk_ids"], user_id)
    hidden = len(chunks) != len(message["chunk_ids"])
    return {
        "id": message["id"],
        "chat_id": message["chat_id"],
        "question": message["question"],
        "hidden": hidden,
        "answer": None if hidden else message["answer"],
        "sources": [] if hidden else [
            {"id": c["id"], "title": c["title"], "heading": c["heading"], "level": c["level"]}
            for c in chunks
        ],
        "search_mode": message["search_mode"],
        "answer_mode": message["answer_mode"],
    }


def check_chat_owner(conn, chat_id, user_id):
    row = conn.execute(
        "SELECT id FROM rbac_lab.chats WHERE id = %s AND user_id = %s", (chat_id, user_id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "대화를 찾을 수 없습니다.")


@app.post("/api/ask")
def ask(body: AskIn, user=Depends(current_user), conn=Depends(get_conn)):
    chat_id = body.chat_id
    if chat_id is not None:
        check_chat_owner(conn, chat_id, user["id"])

    chunks, search_mode = search.search(conn, body.question, user["id"])
    answer, answer_mode = llm.answer(body.question, chunks)

    if chat_id is None:
        chat_id = conn.execute(
            "INSERT INTO rbac_lab.chats (user_id, title) VALUES (%s, %s) RETURNING id",
            (user["id"], body.question[:40]),
        ).fetchone()["id"]
    message = conn.execute(
        """INSERT INTO rbac_lab.messages
               (chat_id, question, answer, chunk_ids, search_mode, answer_mode)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
        (chat_id, body.question, answer, [c["id"] for c in chunks], search_mode, answer_mode),
    ).fetchone()
    # 답변을 만드는 사이 권한이 바뀌었을 수 있으니, 지난 대화를 볼 때와 같은 검사를 거친다.
    return show_message(conn, message, user["id"])


@app.get("/api/chats")
def list_chats(user=Depends(current_user), conn=Depends(get_conn)):
    return conn.execute(
        "SELECT id, title FROM rbac_lab.chats WHERE user_id = %s ORDER BY id DESC LIMIT 30",
        (user["id"],),
    ).fetchall()


@app.get("/api/chats/{chat_id}")
def read_chat(chat_id: int, user=Depends(current_user), conn=Depends(get_conn)):
    check_chat_owner(conn, chat_id, user["id"])
    messages = conn.execute(
        "SELECT * FROM rbac_lab.messages WHERE chat_id = %s ORDER BY id", (chat_id,)
    ).fetchall()
    return [show_message(conn, m, user["id"]) for m in messages]


@app.get("/api/chunks/{chunk_id}")
def read_chunk(chunk_id: int, user=Depends(current_user), conn=Depends(get_conn)):
    chunks = search.read_chunks(conn, [chunk_id], user["id"])
    if not chunks:
        # 없는 번호와 권한 없는 번호에 똑같이 답한다. 있다는 사실도 알려 주지 않는다.
        raise HTTPException(404, "자료를 찾을 수 없습니다.")
    return chunks[0]


# ---------- 관리자: 권한 변경 ----------

@app.get("/api/admin/permissions")
def permissions(admin=Depends(admin_user), conn=Depends(get_conn)):
    return {
        "users": conn.execute(
            "SELECT id, username, role FROM rbac_lab.app_users ORDER BY id"
        ).fetchall(),
        "documents": conn.execute(
            """SELECT d.id, d.title, d.version, min(c.level) AS level
               FROM rbac_lab.documents d JOIN rbac_lab.chunks c ON c.document_id = d.id
               GROUP BY d.id ORDER BY d.id"""
        ).fetchall(),
    }


@app.patch("/api/admin/users/{user_id}")
def change_role(user_id: int, body: RoleIn, admin=Depends(admin_user), conn=Depends(get_conn)):
    if user_id == admin["id"]:
        raise HTTPException(400, "자기 자신의 권한은 바꿀 수 없습니다.")
    row = conn.execute(
        "UPDATE rbac_lab.app_users SET role = %s WHERE id = %s RETURNING id, username, role",
        (body.role, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "사용자를 찾을 수 없습니다.")
    return row


@app.patch("/api/admin/documents/{document_id}")
def change_level(
    document_id: int, body: LevelIn, admin=Depends(admin_user), conn=Depends(get_conn)
):
    # 문서 한 건의 모든 청크를 SQL 한 문장으로 함께 바꾼다.
    changed = conn.execute(
        "UPDATE rbac_lab.chunks SET level = %s WHERE document_id = %s",
        (body.level, document_id),
    ).rowcount
    if changed == 0:
        raise HTTPException(404, "문서를 찾을 수 없습니다.")
    return {"id": document_id, "level": body.level, "changed_chunks": changed}
