"""Compact model inputs while preserving every passage, witness and source locator."""

import json
import re

from scripts.focused_archive import anchored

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


REVIEW_KEY = (
    " The review layout preserves the final reading order. Each ⟦item.index⟧ stands for the exact "
    "sentence in item_text (indices start at one). [label][Pn] links to the same passage URL. "
    "Read the sentences and their cited passages together, and quote the actual words when grading."
)
ITEM_REF = re.compile(r"⟦(R[1-9]\d*|[a-z_]+)\.([1-9]\d*)⟧")
MEMO_LINK = re.compile(r"(\[(P[1-9]\d*), [^\]\n]+\])\(<([^>\n]+)>\)")
LINK_REF = re.compile(r"(\[(P[1-9]\d*), [^\]\n]+\])\[\2\]")


def _url(context, pid):
    row = context["passages"][pid]
    if "url" in row:
        return row["url"]
    edition = context["source_documents"][row["doc"]]["edition"]
    if row.get("text_link") is True:
        return anchored({"url": edition, "proof": {}}, row["text"])["url"]
    return edition + row["url_suffix"]


def compact_links(prompt):
    """Replace only reproducible text fragments and verify exact link round trips."""
    data = json.loads(prompt["input"])
    if not data.get("source_documents") or not data.get("passages"):
        return prompt
    saved = 0
    for pid, row in data["passages"].items():
        if "text_link" in row:
            return prompt
        suffix = row.get("url_suffix", "")
        if not suffix.startswith("#:~:text=") or not row.get("text") or "url" in row:
            continue
        original = _url(data, pid)
        row["text_link"] = True
        del row["url_suffix"]
        if _url(data, pid) == original:
            saved += 1
        else:
            del row["text_link"]
            row["url_suffix"] = suffix
    if not saved:
        return prompt
    note = (
        " text_link marks an exact passage link on its edition. Its text fragment"
        " uses the first and last nine words, or all words for a short excerpt."
    )
    body = _compact(data)
    if len((note + body).encode()) >= len(prompt["input"].encode()):
        return prompt
    return {**prompt, "instructions": prompt["instructions"] + note, "input": body}


def review_text(context):
    """Rebuild the exact visible memo, including every original clickable citation."""
    if "memo_layout" not in context:
        return context["exact_memo"]
    linked = LINK_REF.sub(
        lambda m: f"{m[1]}(<{_url(context, m[2])}>)", context["memo_layout"]
    )
    return ITEM_REF.sub(lambda m: context["item_text"][m[1]][int(m[2]) - 1], linked)


def _review_packet(context):
    memo, items = context.get("exact_memo"), context.get("item_text")
    if (
        not isinstance(memo, str)
        or not isinstance(items, dict)
        or "memo_layout" in context
        or ITEM_REF.search(memo)
        or LINK_REF.search(memo)
    ):
        return context
    layout = MEMO_LINK.sub(
        lambda m: (
            f"{m[1]}[{m[2]}]"
            if m[2] in context["passages"] and m[3] == _url(context, m[2])
            else m[0]
        ),
        memo,
    )
    # Only unambiguous, verbatim sentences qualify. If two items use the same
    # wording or a literal collides with the markup, retain the original words.
    slots = {}
    for item, sentences in items.items():
        if not isinstance(sentences, list) or not re.fullmatch(
            r"R[1-9]\d*|[a-z_]+", item
        ):
            return context
        for i, sentence in enumerate(sentences, 1):
            if not isinstance(sentence, str):
                return context
            slots[sentence] = None if sentence in slots else f"⟦{item}.{i}⟧"
    for sentence, ref in sorted(slots.items(), key=lambda pair: -len(pair[0])):
        if ref and len(sentence) > len(ref) and layout.count(sentence) == 1:
            layout = layout.replace(sentence, ref)
    packed = {k: v for k, v in context.items() if k != "exact_memo"}
    packed["memo_layout"] = layout
    # Search instructions have already been executed. The reviewer grades the original
    # question and the anchored needs against every retrieved passage.
    if isinstance(context.get("needs"), dict):
        packed["needs"] = {
            k: {field: value for field, value in need.items() if field != "search"}
            if isinstance(need, dict)
            else need
            for k, need in context["needs"].items()
        }
    if (
        len((layout + REVIEW_KEY).encode()) >= len(memo.encode())
        or review_text(packed) != memo
    ):
        return context
    return packed


def pack_prompt(prompt):
    """Keep task-only requests byte-identical. Never alter a citation's text or passage ID."""
    context = json.loads(prompt["input"])
    passages = context.get("passages")
    if not isinstance(passages, dict) or not passages or "source_documents" in context:
        return prompt
    plain = {**prompt, "input": _compact(context)}
    documents, doc_ids, packed = {}, {}, {}
    # Newly added review passages cannot renumber documents already read.
    labels = sorted(passages)
    if "item_text" in context and all(re.fullmatch(r"P[1-9]\d*", k) for k in labels):
        labels.sort(key=lambda k: int(k[1:]))
    for pid in labels:
        row = passages[pid]
        if (
            not isinstance(row, dict)
            or not all(isinstance(row.get(k), str) for k in (*DOCUMENT_FIELDS, "url"))
            or "doc" in row
            or "url_suffix" in row
            or "text_link" in row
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
    assembled = {**context, "source_documents": documents, "passages": packed}
    review = _review_packet(assembled)
    key = SOURCE_KEY + (REVIEW_KEY if review is not assembled else "")
    body = _compact(review)
    if len((key + body).encode()) >= len(plain["input"].encode()):
        return plain
    return {
        **prompt,
        "instructions": prompt["instructions"] + key,
        "input": body,
    }


def review_request(stage, prompt):
    """Mark only the stable public evidence at the start of an Astra review.

    Both blocks form one JSON input. The volatile memo, decisions and new
    passages remain outside the 30-minute breakpoint. Every review still
    receives all fields and must assess the full rendered report.
    """
    if (
        stage not in {"review.initial", "review.recheck"}
        or prompt.get("text", {}).get("format", {}).get("name") != "Review"
        or not isinstance(prompt.get("input"), str)
        or REVIEW_KEY not in prompt.get("instructions", "")
    ):
        return prompt
    data = json.loads(prompt["input"])
    docs = data.get("source_documents", {})
    passages = data.get("passages", {})
    ids = tuple(f"P{i}" for i in range(1, 17))
    if not isinstance(docs, dict) or not isinstance(passages, dict):
        return prompt
    for key in ids:
        row = passages.get(key)
        doc = docs.get(row.get("doc")) if isinstance(row, dict) else None
        if (
            not isinstance(doc, dict)
            or not str(doc.get("edition", "")).startswith("https://")
            or not doc.get("available")
            or doc["available"] > data.get("cutoff", "")
        ):
            return prompt
    # Split at a JSON delimiter. Escaped source strings cannot insert a
    # second message, role or breakpoint. Never pay to fill a tiny prefix.
    lead = {key: passages[key] for key in ids}
    if sum(len(row.get("text", "")) for row in lead.values()) < 4600:
        return prompt
    extra = {key: row for key, row in passages.items() if key not in lead}
    head = '{"passages":' + _compact(lead)[:-1]
    rest = (
        ("," + _compact(extra)[1:] if extra else "}")
        + ","
        + _compact({k: v for k, v in data.items() if k != "passages"})[1:]
    )
    if json.loads(head + rest) != data:
        raise ValueError("Review evidence changed during packing")
    content = [
        {
            "type": "input_text",
            "text": head,
            "prompt_cache_breakpoint": {"mode": "explicit"},
        },
        {"type": "input_text", "text": rest},
    ]
    return {**prompt, "input": [{"role": "user", "content": content}]}
