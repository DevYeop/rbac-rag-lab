"""테이블을 만들고 실습 계정과 문서를 넣는다. 다시 실행하면 권한과 등급이 처음 값으로 돌아간다."""
import json
import os
import sys
from pathlib import Path

from auth import hasher, jwt_secret
from db import connect

HERE = Path(__file__).parent
# 이름에 권한을 넣지 않는다. 권한은 바뀔 수 있기 때문이다.
ACCOUNTS = [("mina", "public"), ("joon", "staff"), ("sora", "admin")]


def save_accounts(conn):
    for username, role in ACCOUNTS:
        password = os.environ.get(f"PASSWORD_{username.upper()}", "")
        if len(password) < 8:
            sys.exit(f".env의 PASSWORD_{username.upper()}을 8자 이상으로 채워 주세요.")
        conn.execute(
            """INSERT INTO rbac_lab.app_users (username, password_hash, role)
               VALUES (%s, %s, %s)
               ON CONFLICT (username) DO UPDATE
               SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role""",
            (username, hasher.hash(password), role),
        )


def save_documents(conn):
    documents = json.loads((HERE / "data" / "documents.json").read_text(encoding="utf-8"))
    for doc in documents:
        old = conn.execute(
            "SELECT id, version FROM rbac_lab.documents WHERE title = %s", (doc["title"],)
        ).fetchone()
        if old and old["version"] == doc["version"]:
            # 내용이 그대로면 등급만 되돌린다. 청크 ID와 임베딩은 유지된다.
            conn.execute(
                "UPDATE rbac_lab.chunks SET level = %s WHERE document_id = %s", (doc["level"], old["id"])
            )
            continue

        # 새 문서이거나 버전이 바뀌었으면 청크를 새로 넣는다.
        doc_id = conn.execute(
            """INSERT INTO rbac_lab.documents (title, version) VALUES (%s, %s)
               ON CONFLICT (title) DO UPDATE
               SET version = EXCLUDED.version, updated_at = now()
               RETURNING id""",
            (doc["title"], doc["version"]),
        ).fetchone()["id"]
        conn.execute("DELETE FROM rbac_lab.chunks WHERE document_id = %s", (doc_id,))
        for position, chunk in enumerate(doc["chunks"], start=1):
            conn.execute(
                """INSERT INTO rbac_lab.chunks (document_id, level, position, heading, content)
                   VALUES (%s, %s, %s, %s, %s)""",
                (doc_id, doc["level"], position, chunk["heading"], chunk["content"]),
            )


if __name__ == "__main__":
    jwt_secret()  # 서명 키가 없으면 여기서 멈춘다.
    with connect() as conn, conn.transaction():
        conn.execute((HERE / "schema.sql").read_text(encoding="utf-8"))
        save_accounts(conn)
        save_documents(conn)
        for table in ("app_users", "documents", "chunks"):
            count = conn.execute(f"SELECT count(*) AS n FROM rbac_lab.{table}").fetchone()["n"]
            print(f"rbac_lab.{table}: {count}개")
