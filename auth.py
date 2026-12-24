"""비밀번호 확인, JWT 발급과 검증, 현재 사용자 조회."""
import os
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from db import get_conn

ALGORITHM = "HS256"
hasher = PasswordHasher()  # Argon2id
DUMMY_HASH = hasher.hash("no-such-user")
bearer = HTTPBearer(auto_error=False)


def jwt_secret():
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError(".env의 JWT_SECRET을 32자 이상으로 채워 주세요.")
    return secret


def check_password(conn, username, password):
    """맞으면 사용자, 틀리면 None. 없는 아이디도 똑같이 해시를 계산해 응답 시간을 맞춘다."""
    user = conn.execute(
        "SELECT id, username, password_hash, role FROM rbac_lab.app_users WHERE username = %s",
        (username,),
    ).fetchone()
    try:
        hasher.verify(user["password_hash"] if user else DUMMY_HASH, password)
    except VerificationError:
        return None
    return user


def make_token(user):
    now = datetime.now(timezone.utc)
    minutes = int(os.environ.get("JWT_MINUTES") or 60)
    payload = {
        "sub": str(user["id"]),
        "role": user["role"],  # 비교 수업용. 서버는 이 값으로 권한을 판단하지 않는다.
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, jwt_secret(), algorithm=ALGORITHM)


def read_token(token):
    """서명과 만료를 검증한다. 하나라도 틀리면 예외가 난다."""
    return jwt.decode(
        token, jwt_secret(), algorithms=[ALGORITHM], options={"require": ["sub", "exp"]}
    )


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    conn=Depends(get_conn),
):
    """토큰에서는 '누구인지'만 읽고, '무엇을 볼 수 있는지'는 매 요청 DB에서 읽는다."""
    try:
        payload = read_token(credentials.credentials if credentials else "")
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(401, "다시 로그인해 주세요.")

    user = conn.execute(
        "SELECT id, username, role FROM rbac_lab.app_users WHERE id = %s", (user_id,)
    ).fetchone()
    if user is None:
        raise HTTPException(401, "다시 로그인해 주세요.")
    user["token_role"] = payload.get("role")  # 화면 비교용
    user["token_exp"] = payload["exp"]
    return user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "관리자만 쓸 수 있습니다.")
    return user
