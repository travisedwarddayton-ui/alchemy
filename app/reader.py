"""Reading a document, and asking it questions, without leaving the governance.

WHAT THIS IS

Travis, 2026-09-01: the Documents tab should render the document beside a chat,
the way the NYU reading mode does, and the chat goes to the local model.

WHAT MAKES IT DIFFERENT FROM EVERY OTHER "CHAT WITH YOUR PDF"

The reading surface is the GOVERNED text, not the file. `v_content` already
excludes anything an administrator withheld, anything a policy denied or held,
and anything above the raw text gate. So:

  * a document the policy denies raw text for opens as its classification and
    its summary, and says so, rather than opening as itself
  * the chat is grounded in the same view, so it cannot quote a passage the
    reader is not allowed to see
  * the original bytes are served only when the same rule allows it

That ordering is the product. A reader that renders the file first and asks the
policy afterwards has already leaked it.

EVERY QUESTION IS AN EVENT

A question asked of a document is a read of that document by a person, at a time,
and this product's claim is that it can say what was reached. So it commits to
the chain, with the document, the question, and how many excerpts answered it.

GROUNDING

Excerpts come from the semantic index when embeddings are on, and from term
overlap when they are not, which is honest rather than clever: the answer names
which excerpts it used, and when nothing matches the model is told to say so
instead of reaching for what it remembers.
"""
from __future__ import annotations

import re
from typing import Any

from . import config, db, embed, ledger, llm

MAX_CONTEXT_CHARS = int(__import__("os").getenv("READER_CONTEXT_CHARS", "9000"))
MAX_EXCERPTS = int(__import__("os").getenv("READER_EXCERPTS", "6"))

SYSTEM = (
    "You answer questions about ONE document, using only the excerpts given to "
    "you. The excerpts are numbered; cite the numbers you used, like [2]. "
    "If the excerpts do not answer the question, say exactly that and say what "
    "the document does cover instead. Never fill a gap from general knowledge, "
    "and never describe a part of the document you were not shown. Answer in "
    "the language of the question. Be concise and concrete."
)


def readable(doc_id: str) -> dict[str, Any]:
    """What this person may see of this document, and why.

    One place decides, so the file route, the text route and the chat route can
    never disagree about it.
    """
    listed = db.q("SELECT * FROM v_documents WHERE doc_id = ?", [doc_id])
    meta = db.q("""SELECT d.doc_id, d.filename, d.modality, d.extension, d.status,
                          d.size_bytes, d.brand, d.bucket, d.object_key, d.content_type,
                          c.sensitivity, c.business_category, c.summary,
                          c.contains_personal_data, c.language
                     FROM documents d
                LEFT JOIN doc_classification c USING (doc_id)
                    WHERE d.doc_id = ?""", [doc_id])
    if not meta:
        return {"found": False}
    m = meta[0]
    chunks = db.q("SELECT seq, text FROM v_content WHERE doc_id = ? ORDER BY seq",
                  [doc_id])
    access = db.q("SELECT * FROM doc_access WHERE doc_id = ?", [doc_id])
    a = access[0] if access else {}
    withheld = None
    if not listed:
        withheld = ("This document is not in the governed corpus: it is held, "
                    "denied, still processing, or an administrator excluded it.")
    elif not chunks:
        withheld = ("The raw text of this document is withheld by policy. Its "
                    "classification and summary are shown instead.")
    return {"found": True, "meta": m, "listed": bool(listed),
            "chunks": chunks, "withheld": withheld,
            "allow_raw": bool(chunks) and bool(listed),
            "policy_action": a.get("action"), "policy_rule": a.get("rule_name"),
            "redact_types": a.get("redact_types") or ""}


# ------------------------------------------------------------------- grounding
_WORD = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


def _overlap_rank(question: str, chunks: list[dict[str, Any]],
                  limit: int) -> list[dict[str, Any]]:
    """Term overlap. Used when embeddings are off, and said so in the response
    rather than presented as semantic search."""
    terms = {w.lower() for w in _WORD.findall(question)}
    if not terms:
        return chunks[:limit]
    scored = []
    for c in chunks:
        words = {w.lower() for w in _WORD.findall(c["text"] or "")}
        hit = len(terms & words)
        if hit:
            scored.append((hit / max(1, len(terms)), c))
    scored.sort(key=lambda s: -s[0])
    picked = [dict(c, score=round(s, 3)) for s, c in scored[:limit]]
    return picked or chunks[:limit]


def excerpts_for(doc_id: str, question: str, chunks: list[dict[str, Any]],
                 limit: int = MAX_EXCERPTS) -> tuple[list[dict[str, Any]], str]:
    if config.ENABLE_EMBEDDINGS and embed.available():
        res = embed.search(question, limit=limit * 2)
        rows = [r for r in res.get("results", []) if r.get("doc_id") == doc_id]
        if rows:
            return ([{"seq": r["seq"], "text": r["text"],
                      "score": round(float(r.get("score") or 0), 3)}
                     for r in rows[:limit]], "semantic")
    return _overlap_rank(question, chunks, limit), "keyword"


def ask(doc_id: str, question: str, selection: str = "",
        history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Answer a question about one document, from that document only."""
    view = readable(doc_id)
    if not view["found"]:
        return {"error": "not_found"}
    if not view["allow_raw"]:
        ledger.append("reader.refused", doc_id,
                      {"question": question[:300], "why": view["withheld"]},
                      outcome="refused")
        return {"error": "withheld", "detail": view["withheld"],
                "meta": view["meta"]}
    if not llm.available():
        return {"error": "model_unavailable",
                "detail": "The local model is not reachable, so nothing is "
                          "answered rather than answered badly."}

    picked, mode = excerpts_for(doc_id, question, view["chunks"])
    budget, ctx = MAX_CONTEXT_CHARS, []
    for i, c in enumerate(picked, 1):
        t = (c["text"] or "")[:budget]
        if not t:
            break
        ctx.append(f"[{i}] (part {c['seq']})\n{t}")
        budget -= len(t)

    user = ""
    if selection.strip():
        # The passage the reader pointed at leads, because it is the question
        # behind the question, and burying it in the excerpts loses that.
        user += ("The reader has selected this passage:\n"
                 f"\"\"\"\n{selection.strip()[:2000]}\n\"\"\"\n\n")
    user += (f"Document: {view['meta']['filename']}\n\n"
             "Excerpts:\n" + "\n\n".join(ctx) + f"\n\nQuestion: {question}")

    msgs = [{"role": "system", "content": SYSTEM}]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])[:2000]})
    msgs.append({"role": "user", "content": user})

    try:
        r = llm.client().chat.completions.create(
            model=config.LLM_MODEL, messages=msgs, temperature=0.2,
            max_tokens=900,
            # Same reason as the extraction calls: the served model is a
            # reasoning model, and a reader waiting thirty seconds for a
            # deliberation they never see has left.
            extra_body=llm.NO_THINK)
        answer = (r.choices[0].message.content or "").strip()
    except Exception as exc:                                 # noqa: BLE001
        ledger.append("reader.chat", doc_id,
                      {"question": question[:300], "error": str(exc)[:200]},
                      outcome="failed")
        return {"error": "model_failed", "detail": str(exc)[:200]}

    ledger.append("reader.chat", doc_id, {
        "question": question[:300],
        "selection": bool(selection.strip()),
        "excerpts": len(picked), "grounding": mode,
        "model": config.LLM_MODEL,
    })
    return {"answer": answer, "grounding": mode,
            "excerpts": [{"seq": c["seq"], "score": c.get("score")}
                         for c in picked],
            "model": config.LLM_MODEL}
