"""Tiny dependency-free BM25 search over uploaded document chunks."""
import math
import re
from collections import Counter

from ..models import DocChunk, Document

STOP = set(
    "a an and are as at be by for from has have how i in is it its of on or that the their there "
    "this to was what when where which who will with do does can we our you your about any much "
    "many should would could".split()
)
MIN_SCORE = 1.0


def tokenize(text: str):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 1]


def chunk_text(text: str, size: int = 700):
    """Split on blank lines / headings, merging small paragraphs up to ~size chars."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r", "")) if p.strip()]
    chunks, buf = [], ""
    for p in paras:
        if buf and len(buf) + len(p) > size:
            chunks.append(buf)
            buf = p
        else:
            buf = f"{buf}\n\n{p}" if buf else p
        while len(buf) > size * 2:  # very long paragraph
            chunks.append(buf[:size * 2])
            buf = buf[size * 2:]
    if buf:
        chunks.append(buf)
    return chunks


def index_document(doc: Document):
    doc.chunks.all().delete()
    DocChunk.objects.bulk_create(
        [DocChunk(document=doc, index=i + 1, text=t) for i, t in enumerate(chunk_text(doc.content))]
    )


def search(query: str, k: int = 4):
    """Return up to k hits [{chunk, score}] with score above a relevance floor; [] means 'nothing found'."""
    q = tokenize(query)
    chunks = list(DocChunk.objects.select_related("document"))
    if not q or not chunks:
        return []
    docs = [Counter(tokenize(c.text + " " + c.document.title)) for c in chunks]
    n = len(chunks)
    avg = sum(sum(d.values()) for d in docs) / n or 1
    df = Counter(t for d in docs for t in d)
    hits = []
    for c, d in zip(chunks, docs):
        length = sum(d.values())
        score = 0.0
        for t in set(q):
            if t not in d:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            f = d[t]
            score += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * length / avg))
        if score >= MIN_SCORE:
            hits.append({"chunk": c, "score": round(score, 2)})
    hits.sort(key=lambda h: -h["score"])
    return hits[:k]
