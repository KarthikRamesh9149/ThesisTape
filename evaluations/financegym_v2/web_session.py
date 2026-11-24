"""Bind each model-directed public search to its request, dated passages and metered assignment."""

import json
from pathlib import Path
from urllib.parse import urlsplit

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .evidence import Passage, day, digest
from .gateway import PublicGateway


class PendingSearch(Exception):
    """A partially completed assignment has not recorded its next web request."""


def validate_passages(passages, cutoff):
    for passage in passages:
        link = urlsplit(passage.url)
        if (
            day(passage.available) > day(cutoff)
            or link.scheme != "https"
            or not link.hostname
        ):
            raise CaseError("Ineligible passage in web search response")


class WebSession:
    def __init__(self, task, directory):
        self.task = task
        self.directory = Path(directory)
        self.policy = digest(
            json_bytes(
                {
                    "source": "dated-public-web/1",
                    "question": task.question,
                    "cutoff": task.cutoff,
                    "seeded_editions": 0,
                }
            )
        )
        self.gateway = None

    def bind(self, record, save=None):
        """Replay committed receipts when present. Only the funded meter supplies a save callback."""
        if (
            record["corpus_sha256"] != self.policy
            or record["ticket"]["cutoff"] != self.task.cutoff
            or record["ticket"]["question"] != self.task.question
        ):
            raise CaseError("Web search does not match assignment")

        def search(jobs, cutoff):
            if cutoff != self.task.cutoff:
                raise CaseError("Changed web search cutoff")
            if self.directory.is_symlink() or self.directory.parent.is_symlink():
                raise CaseError("Invalid web search directory")
            request = {
                "policy": self.policy,
                "max_date": cutoff,
                "jobs": [j.model_dump() for j in jobs],
            }
            key = digest(json_bytes(request))
            path = self.directory / (key + ".json")
            seen = record.get("web_receipts", {})
            if key in seen:
                raw = read_saved_file(path)
                if digest(raw) != seen[key]:
                    raise CaseError("Web search receipt changed")
                envelope = json.loads(raw)
            elif save is None:
                raise PendingSearch
            else:
                # Uncommitted files can only precede the next model call. Rebuild from the
                # gateway's original-edition cache before binding the receipt to the meter.
                self.directory.mkdir(parents=True, exist_ok=True)
                if self.gateway is None:
                    self.gateway = PublicGateway(
                        self.task, self.directory, self.directory
                    )
                    self.gateway.library = []
                start = len(self.gateway.health)
                result = self.gateway(jobs, cutoff)
                validate_passages(result, cutoff)
                envelope = {
                    "request": request,
                    "passages": [p.public() for p in result],
                    "search_health": self.gateway.health[start:],
                }
                raw = json_bytes(envelope)
                if path.is_symlink():
                    raise CaseError("Invalid web search receipt path")
                publish(path, raw)
                record.setdefault("web_receipts", {})[key] = digest(raw)
                save()
            if envelope["request"] != request:
                raise CaseError("Web search receipt contains a different request")
            result = [Passage(**p) for p in envelope["passages"]]
            validate_passages(result, cutoff)
            return result

        return search
