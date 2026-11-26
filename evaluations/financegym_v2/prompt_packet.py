"""Compact model inputs while preserving every passage, witness and source locator."""

import json
import re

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
    return context["source_documents"][row["doc"]]["edition"] + row["url_suffix"]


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
