"""Compact model inputs while preserving every passage, witness and source locator."""

import json

DOCUMENT_FIELDS = ("title", "publisher", "edition", "available", "kind")
SOURCE_KEY = (
    " Passage doc IDs refer to source_documents for title, publisher, edition, date and kind."
    " Append url_suffix to the edition for the page URL, or use url when provided."
    " Cite the original passage IDs."
)


def _compact(context):
    return json.dumps(
        context, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def pack_prompt(prompt):
    """Keep task-only requests byte-identical. Never alter a citation's text or passage ID."""
    context = json.loads(prompt["input"])
    passages = context.get("passages")
    if not isinstance(passages, dict) or not passages or "source_documents" in context:
        return prompt
    plain = {**prompt, "input": _compact(context)}
    documents, doc_ids, packed = {}, {}, {}
    for pid in sorted(passages):
        row = passages[pid]
        if (
            not isinstance(row, dict)
            or not all(isinstance(row.get(k), str) for k in (*DOCUMENT_FIELDS, "url"))
            or "doc" in row
            or "url_suffix" in row
        ):
            return plain
        identity = tuple(row[k] for k in DOCUMENT_FIELDS)
        if identity not in doc_ids:
            doc = f"D{len(documents) + 1}"
            doc_ids[identity] = doc
            documents[doc] = {k: row[k] for k in DOCUMENT_FIELDS}
        entry = {k: v for k, v in row.items() if k not in DOCUMENT_FIELDS}
        entry["doc"] = doc_ids[identity]
        if row["edition"] and row["url"].startswith(row["edition"]):
            entry["url_suffix"] = entry.pop("url")[len(row["edition"]) :]
        packed[pid] = entry
    body = _compact({**context, "source_documents": documents, "passages": packed})
    if len((SOURCE_KEY + body).encode()) >= len(plain["input"].encode()):
        return plain
    return {
        **prompt,
        "instructions": prompt["instructions"] + SOURCE_KEY,
        "input": body,
    }
