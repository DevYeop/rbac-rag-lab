"""권한 조건이 들어간 청크 검색."""
import re

import llm

TOP_K = 4
MIN_SIMILARITY = 0.4  # 실습 문서로 재어 보고 정한 값. 자료가 바뀌면 다시 정한다.

COLUMNS = """
    c.id, c.level, c.position, c.heading, c.content,
    d.title, d.version, d.updated_at
"""

# 모든 조회가 이 조건을 함께 쓴다.
# user_id만 JWT에서 꺼내고, 권한은 사용자 행의 role(지금 DB 값)을 쓴다.
READABLE_CHUNKS = """
    FROM rbac_lab.chunks c
    JOIN rbac_lab.documents d ON d.id = c.document_id
    JOIN rbac_lab.app_users u ON u.id = %(user_id)s
    WHERE (c.level = 'public'
           OR (c.level = 'staff' AND u.role IN ('staff', 'admin'))
           OR u.role = 'admin')
"""


def split_terms(question):
    """'휴가는 며칠' -> {'휴가', '가는', '며칠'}. 조사가 붙어도 찾도록 두 글자씩 자른다."""
    terms = set()
    for word in re.findall(r"\w+", question.lower()):
        terms.update(word[i : i + 2] for i in range(len(word) - 1))
    return sorted(terms)


def search_by_keyword(conn, question, user_id):
    terms = split_terms(question)
    return conn.execute(
        f"""
        SELECT * FROM (
            SELECT {COLUMNS},
                   (SELECT count(*) FROM unnest(%(terms)s::text[]) AS term
                    WHERE strpos(lower(d.title || ' ' || c.heading || ' ' || c.content), term) > 0
                   ) AS score
            {READABLE_CHUNKS}
        ) AS found
        WHERE score >= %(min_score)s
        ORDER BY score DESC, id
        LIMIT %(limit)s
        """,
        {
            "terms": terms,
            "user_id": user_id,
            "min_score": max(1, len(terms) * 0.3),
            "limit": TOP_K,
        },
    ).fetchall()


def search_by_vector(conn, question_vector, user_id):
    return conn.execute(
        f"""
        SELECT {COLUMNS}, 1 - (c.embedding <=> %(vector)s::vector) AS score
        {READABLE_CHUNKS}
          AND 1 - (c.embedding <=> %(vector)s::vector) >= %(min_score)s
        ORDER BY c.embedding <=> %(vector)s::vector
        LIMIT %(limit)s
        """,
        {
            "vector": str(question_vector),
            "user_id": user_id,
            "min_score": MIN_SIMILARITY,
            "limit": TOP_K,
        },
    ).fetchall()


def embeddings_ready(conn):
    """키가 있고, 모든 청크에 임베딩이 채워졌을 때만 벡터 검색을 쓴다."""
    if not llm.has_key():
        return False
    row = conn.execute(
        "SELECT count(*) AS total, count(embedding) AS filled FROM rbac_lab.chunks"
    ).fetchone()
    return row["total"] > 0 and row["total"] == row["filled"]


def search(conn, question, user_id):
    """(청크 목록, 검색 방식)을 돌려준다."""
    if embeddings_ready(conn):
        try:
            vector = llm.embed([question])[0]
            return search_by_vector(conn, vector, user_id), "vector"
        except llm.OpenAIError as error:
            print("임베딩 호출 실패, 키워드 검색으로 바꿉니다:", type(error).__name__)
    return search_by_keyword(conn, question, user_id), "keyword"


def read_chunks(conn, chunk_ids, user_id):
    """ID로 원문을 읽는다. 검색과 같은 권한 조건을 건다."""
    return conn.execute(
        f"""
        SELECT {COLUMNS}
        {READABLE_CHUNKS}
          AND c.id = ANY(%(ids)s::bigint[])
        ORDER BY array_position(%(ids)s::bigint[], c.id)
        """,
        {"user_id": user_id, "ids": chunk_ids},
    ).fetchall()
