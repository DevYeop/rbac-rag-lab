"""토큰의 role을 믿으면 생기는 일을 비교한다.

권한 변경은 트랜잭션 안에서만 하고 끝나면 되돌린다. 실제 API에는 이 방식이 없다.
"""
import sys

from auth import make_token, read_token
from db import connect

# {role} 자리에 무엇을 넣느냐만 다르다.
FIND_TITLES = """
    SELECT DISTINCT d.id, d.title, c.level
    FROM rbac_lab.chunks c
    JOIN rbac_lab.documents d ON d.id = c.document_id
    JOIN rbac_lab.app_users u ON u.id = %(user_id)s
    WHERE d.title LIKE '연봉%%'
      AND (c.level = 'public'
           OR (c.level = 'staff' AND {role} IN ('staff', 'admin'))
           OR {role} = 'admin')
    ORDER BY d.id
"""


def show(label, rows):
    print(f"\n[{label}]")
    for row in rows:
        print(f"  {row['level']:<6} | {row['title']}")


sys.stdout.reconfigure(encoding="utf-8")
with connect() as conn, conn.transaction(force_rollback=True):
    joon = conn.execute(
        "UPDATE rbac_lab.app_users SET role = 'staff' WHERE username = 'joon' RETURNING id, role"
    ).fetchone()
    token = make_token(joon)
    print("1. joon이 staff일 때 로그인해서 토큰을 받았다.")

    conn.execute("UPDATE rbac_lab.app_users SET role = 'public' WHERE id = %s", (joon["id"],))
    print("2. 관리자가 joon을 public으로 내렸다. 토큰은 아직 만료되지 않았다.")
    print("3. 같은 토큰으로 '연봉' 문서를 찾는다.")

    payload = read_token(token)  # 서명도 맞고 만료도 안 됐으니 통과한다.
    values = {"user_id": int(payload["sub"]), "token_role": payload["role"]}

    wrong = conn.execute(FIND_TITLES.format(role="%(token_role)s"), values).fetchall()
    show(f"잘못된 방식: 토큰의 role({payload['role']})을 믿음", wrong)

    right = conn.execute(FIND_TITLES.format(role="u.role"), values).fetchall()
    show("이 앱의 방식: 사용자 행의 현재 role을 읽음", right)
