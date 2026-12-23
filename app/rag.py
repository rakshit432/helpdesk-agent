"""Policy search: Markdown sections -> embeddings in pgvector -> hybrid search."""
import hashlib
import re
from functools import lru_cache

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from . import config

DIM = 384
STOP = set("""a an and any are as at be by can could do does for from get have has how i if in is it its me my
of on or our should the their there to we what when where which who will with would you your am was much many
long need tell about please company policy policies lumora""".split())


def stem(word: str) -> str:
    for end in ("ing", "ies", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)] + ("y" if end == "ies" else "")
    return word


def keywords(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


@lru_cache(maxsize=1)
def _bge():
    from fastembed import TextEmbedding
    return TextEmbedding("BAAI/bge-small-en-v1.5")


def _hash_embed(text: str) -> np.ndarray:
    """Word-hashing vector. Needs no model download, but only matches shared words."""
    vec = np.zeros(DIM, dtype=np.float32)
    for w in keywords(text):
        vec[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1
    return vec / (np.linalg.norm(vec) or 1)


def embed(texts: list[str], is_query: bool = False) -> list[np.ndarray]:
    if config.EMBEDDINGS == "hash":
        return [_hash_embed(t) for t in texts]
    return list(_bge().query_embed(texts) if is_query else _bge().embed(texts))


def load_sections() -> list[dict]:
    """One chunk per numbered section, so each citation points at one rule."""
    out = []
    for path in sorted((config.ROOT / "policies").glob("*.md")):
        title, *parts = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)
        for part in parts:
            heading, body = part.split("\n", 1)
            number, name = heading.split(" ", 1)
            out.append({"ref": f"{path.stem} §{number}",
                        "title": f"{title.strip('# \n')} - {name.strip()}", "body": body.strip()})
    return out


def _connect():
    conn = psycopg.connect(config.DATABASE_URL, row_factory=dict_row)
    register_vector(conn)
    return conn


def ingest() -> int:
    sections = load_sections()
    vectors = embed([f"{s['title']}\n{s['body']}" for s in sections])
    with _connect() as conn:
        conn.execute("DROP TABLE IF EXISTS policy_chunks")
        conn.execute(f"""CREATE TABLE policy_chunks (
            ref text PRIMARY KEY, title text, body text, embedding vector({DIM}),
            tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', title || ' ' || body)) STORED)""")
        for s, v in zip(sections, vectors):
            conn.execute("INSERT INTO policy_chunks (ref,title,body,embedding) VALUES (%s,%s,%s,%s)",
                         (s["ref"], s["title"], s["body"], v))
    return len(sections)


def search(question: str, k: int = 4) -> list[dict]:
    """Merge the vector and keyword rankings with reciprocal rank fusion."""
    vector = embed([question], is_query=True)[0]
    terms = " OR ".join(re.findall(r"[A-Za-z0-9]+", question)) or "none"
    with _connect() as conn:
        return conn.execute("""
          WITH v AS (SELECT ref, row_number() OVER (ORDER BY embedding <=> %(v)s) r
                     FROM policy_chunks ORDER BY embedding <=> %(v)s LIMIT 10),
               q AS (SELECT websearch_to_tsquery('english', %(t)s) AS query),
               t AS (SELECT ref, row_number() OVER (ORDER BY ts_rank(tsv, q.query) DESC) r
                     FROM policy_chunks, q WHERE tsv @@ q.query
                     ORDER BY ts_rank(tsv, q.query) DESC LIMIT 10)
          SELECT c.ref, c.title, c.body FROM policy_chunks c
            LEFT JOIN v USING (ref) LEFT JOIN t USING (ref)
          WHERE v.ref IS NOT NULL OR t.ref IS NOT NULL
          ORDER BY coalesce(1.0/(60+v.r),0) + coalesce(1.0/(60+t.r),0) DESC LIMIT %(k)s""",
                            {"v": vector, "t": terms, "k": k}).fetchall()
