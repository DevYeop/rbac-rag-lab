"""임베딩이 비어 있는 청크를 채운다. OPENAI_API_KEY를 넣은 뒤 한 번 실행한다."""
import sys

import llm
from db import connect

if not llm.has_key():
    sys.exit(".env의 OPENAI_API_KEY가 비어 있습니다. 키가 없어도 키워드 검색은 됩니다.")

with connect() as conn:
    chunks = conn.execute(
        """SELECT c.id, d.title, c.heading, c.content
           FROM rbac_lab.chunks c JOIN rbac_lab.documents d ON d.id = c.document_id
           WHERE c.embedding IS NULL ORDER BY c.id"""
    ).fetchall()
    if chunks:
        vectors = llm.embed([f"{c['title']}\n{c['heading']}\n{c['content']}" for c in chunks])
        for chunk, vector in zip(chunks, vectors, strict=True):
            conn.execute(
                "UPDATE rbac_lab.chunks SET embedding = %s::vector WHERE id = %s",
                (str(vector), chunk["id"]),
            )
    print(f"임베딩을 채운 청크: {len(chunks)}개")
