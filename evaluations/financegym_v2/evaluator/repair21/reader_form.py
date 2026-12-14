"""Single-file offline response form. Takes verified reader rows, never the private key."""

import csv
import json
from io import StringIO
from pathlib import Path

from ...evidence import digest
from ...quality_account import require
from . import reader


def report_view(row):
    spans = iter(reader.claims(row))
    content = []
    for line in row["report"].splitlines():
        if reader.REFERENCE.search(line):
            text, ids = next(spans)
            content.append([text, sorted(ids, key=lambda pid: int(pid[1:]))])
        elif line.startswith("## "):
            content.append([line[3:], []])
        elif line and not line.startswith(("# ", "As of ", "[source-")):
            # Never silently omit an unfamiliar paragraph in the reading view.
            require(
                line in {s["url"] for s in row["support"].values()}, "Unknown prose"
            )
    require(next(spans, None) is None, "Incomplete reading view")
    return {
        "question": row["question"],
        "cutoff": row["cutoff"],
        "original": row["report"],
        "content": content,
        "sources": {
            pid: {**s, "parts": reader.ADDRESS.split(s["text"])}
            for pid, s in sorted(row["support"].items())
        },
    }


def payload(rows):
    files = reader.materials(rows)
    template = list(csv.reader(StringIO(files["scores.csv"].decode())))
    require(len(template) > 1, "No released reports")
    return {
        "book": digest(files["book.html"]),
        "rules": reader.NOTICE,
        "reports": {key: report_view(row) for key, row in sorted(rows.items())},
        "fields": template[0],
        "items": [line[:3] for line in template[1:]],
    }


def render(rows):
    # Do not turn report text, URLs or pasted drafts into executable HTML.
    data = json.dumps(payload(rows), ensure_ascii=True, allow_nan=False).replace(
        "<", r"\u003c"
    )
    template = Path(__file__).with_name("reader_form.html").read_text(encoding="utf-8")
    require(template.count("{{BOOK}}") == 1, "Invalid form template")
    return template.replace("{{BOOK}}", data).encode()


def write(rows, folder, destination):
    require(
        destination.suffix.lower() == ".html"
        and not destination.resolve().is_relative_to(folder.resolve()),
        "Write a separate HTML file outside the sealed packet",
    )
    data = render(rows)
    with destination.open("xb") as output:
        output.write(data)
    return digest(data)
