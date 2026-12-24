"""DB 연결."""
import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()


def connect():
    # autocommit: SQL 한 문장이 끝나면 바로 저장된다. 권한 변경이 다음 요청에 곧장 보인다.
    # prepare_threshold=None: Neon pooler에서 준비된 문장을 쓰지 않는다.
    return psycopg.connect(
        os.environ["DATABASE_URL"],
        autocommit=True,
        row_factory=dict_row,
        prepare_threshold=None,
    )


def get_conn():
    """요청 하나가 연결 하나를 쓰고 닫는다."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
