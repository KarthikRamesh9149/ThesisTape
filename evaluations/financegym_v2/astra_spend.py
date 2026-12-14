"""Reconcile the development-only authority. This module cannot start a run."""

from decimal import Decimal as D

from scripts.run_checkpoint import receipt_path

from . import fresh_spend, screen_spend
from .evidence import digest
from .quality_account import pinned, require

NAME = "TT-ASTRA-20261214-83"
AUTHORITY = "06823a4d5b832a2e94fea4dda87d8c6ebb57779662cc5839e6e9e7f2e12d21bb"
CLOSED = (
    "068bf605e61151e1df165fd56b0bc45aa5b69f51100e56687ee822c92927999e",
    "090304a37aa6ca3d67887989f019738fb2a7c22565de9626bf2615ef18501617",
    "7842237fbb6f3faaed6595781e5d8d93c663bf4ac15538b4dafe8ec31c967984",
    "12abea22d350645a3d52f3aa252fbe139f558d04cbec14350ef72f6418dffe9e",
    "2561e130dca20a756737667650f36328e7f1f5e95ee59119f36f69fad5d9b6fd",
    "8e80db11733bbdb3520666ffd851553bb3c0c3582aedca81869a0a62b0540a70",
    "356f91f314a8d21cdfd22a321fc178ad17cde7b96eb3ab60f882cd9f069d546d",
    "703dcc3a06c428ae419edb73e41a8cbcbe75845ee389c9ace916726c7ee0ac51",
    "da788690197d5870518bc7a1706502b1d9ef33a4290df5494e16b9cc724cf34d",
    "d76c8e6f1c9d06c01cac20f316ba46c43f43fa63af7f63105f2aae5bd5e60960",
    "b678db40550481871905660e4ae52bb93b1fce18db10f4da1021eaf50ac7368e",
    "9a5779e816ff6aa7df973cae01fa443d0d024dcc0faffa7ba2ba3eead8f2d104",
    "7216f5a510bc6a28221cd4dd099c52796fbed12a5ce82b69e7550a73f34e7d05",
    "7b9fb1415efe6ab70ace6aad4358d3fb28796944a15fab8b22780326441025cb",
    "8d66d4b9812ecf75a79d6fe62fd77f29d596cbf26d41aa03956544f93ebd5e8d",
    "201021f966d8a94af52fc72f6ee94504ec9fd8bc1a5b0247848fc24bae38941a",
    "c1a52c153deb8b425368070b23a264c0f71e24bdf1add1c6a1bd844d2a6d022a",
    "9d9f0a5b10505e2190be7c45a94feda7427eda41009668046babe2b2a7f94be7",
    "1392a1a74324864ee477721799a153e37b3d37361fd7cf6ad06bcc8d812434c5",
    "dec42defd58de1c7ee7eaa03f03e6e825bbdb5363a8d288cf12bcdab009ce402",
    "4a5807bd76957245c11d9b9dcdd8dd0bb3e934cd2c3437434acb7fef7cbb4064",
    "ed6d5a488f6188664577603bc50c96785cafb603eb28ca5e9c21e66763527f77",
    "48b39e9f97e2900f53e65ff0dcb39bf16be40baf255a2bdfc2f1bbfdfbd2a5c4",
    "19227c4567c6c5bcda0e23168487a42fee7626352cd1ee0a9f49ee5424e7193b",
    "8b39387c1def57aeafc2738622d1a2d7f72d647c00f175e03fee16c87f90be87",
    "58d2226d6e3a4b6108c556fca9cf6023ac45228fbf1061d917c106546e4bc083",
)
OPENING = D("167.5722916")
LIMIT = D(83)
CAPS = {"v1": D(".30"), "adaptive": D(".85")}
INTERRUPTED = "e4347e1863e44e6680d10fa41b3e47958474faee81c7005b727874cc73e82d03"
FAILED = fresh_spend.FailedDispatch(
    "32c0980cf6ecfb838ae1b3ec1f96e88905af3dbf600cdbe4ed59ab97f3c4e12d",
    "payments",
    "bcce4fe828b4d29f2373d7861092599e8d00373dd3fc5f1533c3ccdf82a58ac9",
    "36ace05f9ce4bbb4bcc6bdb64c85de66ac7fb5183a73ad6719f176b2edf8df8a",
    "lead.memo",
    D("0.0584775"),
)

# These requests had a provider error response and no usage receipt. Keep
# the full maximum of each in the cumulative exposure, never as a credit.
SERVICE_STOPS = {
    4: (INTERRUPTED, FAILED),
    13: (
        "20a3e3c66c97dfa1ec5e2f52a5af8d6674da0419b47c14ff18ae564f5f30b605",
        fresh_spend.FailedDispatch(
            "bcc17a738588debf044fcb0dc91590bda9360ab5792757024c28eddf231d36c4",
            "domestic-demand",
            "8f9b85427ffa2be4ba1aad506e4e621272518aa43007e51c19674107372460a6",
            "b1337727d3b20b267abcfcd92cd24ab886b153ba8dbbfd845a3338857ada7dd7",
            "lead.memo",
            D("0.059985"),
        ),
    ),
}
RETAINED = sum((failure.maximum for _, failure in SERVICE_STOPS.values()), D(0))


def _continuation(folder, close, work, n):
    if "continuation" not in close:
        require(
            n != 1 and n not in SERVICE_STOPS and not close.get("previous_stop"),
            "Missing development continuation",
        )
        return
    saved = pinned(folder / "resumption.json", close["continuation"])
    before = pinned(work / f"interrupted-{n:02d}.json", close["previous_stop"])
    require(
        saved["old"] == close["previous_stop"]
        and saved["reg"] == before["registration"] == close["registration"]
        and before["pending"]
        and not before["closed"]
        and not close.get("stop")
        and all(close["rows"][k] == v for k, v in before["rows"].items()),
        "Unverified restart",
    )
    if n in SERVICE_STOPS:
        stopped, incident = SERVICE_STOPS[n]
        require(
            close["previous_stop"] == stopped
            and saved["previous"].keys() == set(before["pending"])
            and D(saved["retained"]) == incident.maximum
            and before["stop"] == "CaseError"
            and close["registration"] == incident.registration,
            "Unrecognised interrupted comparison",
        )
    for label, original in saved["previous"].items():
        calls = close["rows"][label]["attempts"]["primary"]["calls"]
        keep = original["preserve"]
        require(
            {c["stage"]: c["receipt"] for c in calls[: len(keep)]} == keep
            and sum((D(c["cost"]) for c in calls[: len(keep)]), D(0))
            == D(original["cost"]),
            "Changed pre-interruption charge",
        )


def _audit(folder, close, plan, seen):
    expected = set()
    totals = D(0)
    for ticket in plan["tickets"]:
        key = ticket["case"]
        arm = ticket["arm"]
        row = close["rows"][key]
        cap = (
            ADAPTIVE_CAPS.get(close["registration"], CAPS[arm])
            if arm == "adaptive"
            else CAPS[arm]
        )
        require(
            D(ticket["cap_usd"]) == cap
            and set(row["attempts"]) in ({"primary"}, {"primary", "recovery"})
            and ("recovery" not in row["attempts"] or arm == "adaptive"),
            "Changed case attempts or cap",
        )
        bill = D(0)
        incident = next(
            (
                stop
                for _, stop in SERVICE_STOPS.values()
                if close["registration"] == stop.registration and key == stop.case
            ),
            None,
        )
        if incident:
            require(
                arm == "adaptive"
                and set(row["attempts"]) == {"primary"}
                and row["state"] == "interrupted"
                and not row["release"]
                and D(row["cost"]) + incident.maximum <= D(row["peak"]),
                "Invalid service failure disposition",
            )
        for tag in ("primary", "recovery"):
            if tag not in row["attempts"]:
                continue
            loc = folder / key / key
            area = (loc / "recovery" if tag == "recovery" else loc) / arm
            record = row["attempts"][tag]
            expected.add(area / "run.json")
            if incident:
                expected.add(
                    area / f"provider-request-{digest(incident.stage.encode())}.json"
                )
            for charge in record["calls"]:
                stage = charge["stage"]
                expected.add(receipt_path(area, stage))
                expected.add(area / f"provider-request-{digest(stage.encode())}.json")
            bill += fresh_spend._meter(
                area,
                record,
                ticket,
                close["registration"],
                seen,
                cap - bill,
                upgraded=True,
                incident=incident,
            )
        require(
            bill == D(row["cost"]) <= D(row["peak"]) <= cap, "Incorrect comparison cost"
        )
        totals += bill
    found = {
        p
        for glob in ("run.json", "receipts/*.json", "provider-request-*.json")
        for p in folder.rglob(glob)
    }
    require(
        found == expected
        and not any(p.is_symlink() for p in folder.rglob("*"))
        and totals == D(close["settled"]),
        "Extra or missing requests, receipts or cost",
    )
    return totals


VALIDATION = "d0910f21dd3343b790db03bda4863f1fabd3d0577edf33334bd8963e0625fddf"
FOLLOW_UP = "869ec8e2054024c73369781362dcca1c09e6bd902404acc8ef7f8b32a7a42d13"
DELIVERY = "1db15770f1156982db02927a59ad97f5ff61e39168534e0c3566337cfdd82fa2"
TRANSFER = "75e6c3ecb938ce0bceda4f24af6024a19a06d8a1c86bfd70a7120d42dfc55f25"
REGRESSION = "b7ea3fa49384e6fd7123cd3e4c0e32a142e33e0c52fe9d4a9dde0a4b8e9675da"
ROUNDING = "943619740e796ca9ec8bf3807f48d24defee9f11db08fd9228d3748227c464ae"

DELIVERY_11 = "94c08b8f2a5f10527360602b3a03d832d726fb8bddc28f51306752adf6ee01c1"

DELIVERY_12 = "7aec2ce200f215479762fd441be951c17d41c842e380c4b7679f5741ed531b06"

DELIVERY_13 = "bcc17a738588debf044fcb0dc91590bda9360ab5792757024c28eddf231d36c4"

DELIVERY_14 = "e0dda4c474151eac0529afab429afba8c9bea487640f7b314e698e9ac6dfc1e8"

DELIVERY_15 = "6706f3c008e8a276aaa7ef2b5edb5c9be2222a7dc3d1a8912bd072d3f9f34c4b"

DELIVERY_16 = "7fd74dd7bb441f181943f06703b3f0d3b20731729ab636fa879f5eeaeeaabd20"

DELIVERY_17 = "49952174fef9adf7fbdfa8d5122053ca16ef6e0a0c3d6fcc8d4b9170f0553a63"

DELIVERY_18 = "17584e3af2faa960a1d6bb319f957a0bd0a85e4baf4c4cfdab9f069dfa034cdb"

DELIVERY_19 = "41927f8f286d3240e97fdcaab9ce9179d122895732e1b507d59751d2a483a57d"

ADAPTIVE_CAPS = {
    "7e6a1e34635056eaee4f311d9b7769687f1c7565e2ac92188a212489d2cc3050": D("0.42"),
    "737a1115b3daf35497cc0dbfcdd7bf853fed616fa6da479b56b4164dc9e0680c": D("0.46"),
    "237006d9d5d2c0a0d792731f45e15ede7e70703c132ee31b24e917e9869d5581": D("0.46"),
    "9175547eb15d62a6cd2f04cae3d2d098410ecaffb67897deada63b055c7df88c": D("0.65"),
    "19ad9da462a9a6793148eaae347e4ab43f25e9ba0d4b30e36215844f0638b6b3": D("0.65"),
    "8197221f39d11e06ef91531da663bbb19195e3cbd169cae15bf36ca769bf6fef": D("0.65"),
    "9a3f5931aac245919dfdb2652c0c3b6b3645e24860221404a212ff2a53758972": D("0.65"),
    DELIVERY_13: D(".65"),
    DELIVERY_15: D(".65"),
    DELIVERY_17: D(".65"),
    DELIVERY_18: D(".46"),
    DELIVERY_19: D(".62"),
}


# Only the unspent balance of this development authority may continue past
# the 19th close. Earlier screens and the official launcher retain their own
# limits. The balance includes all unresolved requests, even across restarts.
CARRY_SETTLED = D("229.4584725")
CARRY_HELD = D("0.1608275")
CARRY_LIMIT = D("20.95")
# Registration -> (panel number, pairs), sealed after provider receipt audit.
PAIRED = {
    "7e6a1e34635056eaee4f311d9b7769687f1c7565e2ac92188a212489d2cc3050": (26, 2),
    "737a1115b3daf35497cc0dbfcdd7bf853fed616fa6da479b56b4164dc9e0680c": (25, 4),
    "237006d9d5d2c0a0d792731f45e15ede7e70703c132ee31b24e917e9869d5581": (24, 4),
    "9175547eb15d62a6cd2f04cae3d2d098410ecaffb67897deada63b055c7df88c": (23, 8),
    "19ad9da462a9a6793148eaae347e4ab43f25e9ba0d4b30e36215844f0638b6b3": (22, 8),
    "8197221f39d11e06ef91531da663bbb19195e3cbd169cae15bf36ca769bf6fef": (21, 8),
    "9a3f5931aac245919dfdb2652c0c3b6b3645e24860221404a212ff2a53758972": (20, 8),
}


def development_available(prior, held, credit):
    """Unused development dollars after old and new commitments, never a new grant."""
    require(
        all(isinstance(x, D) and x.is_finite() for x in (prior, held, credit))
        and prior >= CARRY_SETTLED
        and held >= CARRY_HELD
        and credit >= 0,
        "Unverified development balance",
    )
    used = (prior - CARRY_SETTLED) + (held - CARRY_HELD)
    return max(
        D(0), min(CARRY_LIMIT - used, OPENING + LIMIT - prior - held, credit - held)
    )


def _validation_funding(work, registration, plan, prior, held, allocation):
    """Check each validation panel against the shared ceiling and its protocol."""
    arms = set(CAPS)
    if registration == VALIDATION:
        filename, expected, tickets_per_arm, limit = "protocol.md", 5, 16, D("18.40")
    elif registration == FOLLOW_UP:
        filename, expected, tickets_per_arm, limit = "followup.md", 6, 12, D("13.80")
    elif registration == DELIVERY:
        filename, expected, tickets_per_arm, limit = "delivery.md", 7, 12, D("13.80")
    elif registration == TRANSFER:
        filename, expected, tickets_per_arm, limit = "transfer.md", 8, 12, D("13.80")
    elif registration == REGRESSION:
        # Replay only previously undelivered questions. No additional V1 calls.
        filename, expected, tickets_per_arm, limit = (
            "repair-regression.md",
            9,
            3,
            D("2.55"),
        )
        arms = {"adaptive"}
    elif registration == ROUNDING:
        filename, expected, tickets_per_arm, limit = (
            "rounding-regression.md",
            10,
            1,
            D("0.85"),
        )
        arms = {"adaptive"}
    elif registration == DELIVERY_11:
        filename, expected, tickets_per_arm, limit = "panel-11.md", 11, 6, D("5.10")
        arms = {"adaptive"}
    elif registration == DELIVERY_12:
        filename, expected, tickets_per_arm, limit = "panel-12.md", 12, 3, D("2.55")
        arms = {"adaptive"}
    elif registration == DELIVERY_13:
        filename, expected, tickets_per_arm, limit = "panel-13.md", 13, 12, D("11.40")
    elif registration == DELIVERY_14:
        filename, expected, tickets_per_arm, limit = "panel-14.md", 14, 3, D("2.55")
        arms = {"adaptive"}
    elif registration == DELIVERY_15:
        filename, expected, tickets_per_arm, limit = "panel-15.md", 15, 6, D("3.90")
        arms = {"adaptive"}
    elif registration == DELIVERY_16:
        filename, expected, tickets_per_arm, limit = "panel-16.md", 16, 3, D("2.55")
        arms = {"adaptive"}
    elif registration == DELIVERY_17:
        filename, expected, tickets_per_arm, limit = "panel-17.md", 17, 1, D("0.65")
        arms = {"adaptive"}
    elif registration == DELIVERY_18:
        filename, expected, tickets_per_arm, limit = "panel-18.md", 18, 4, D("1.84")
        arms = {"adaptive"}
    elif registration == DELIVERY_19:
        filename, expected, tickets_per_arm, limit = "panel-19.md", 19, 1, D("0.62")
        arms = {"adaptive"}
    elif registration in PAIRED:
        expected, tickets_per_arm = PAIRED[registration]
        filename = f"panel-{expected:02d}.md"
        limit = tickets_per_arm * (CAPS["v1"] + ADAPTIVE_CAPS[registration])
        require(
            expected > 19
            and 0 < tickets_per_arm <= 16
            and plan["amendment"] == AUTHORITY
            and all(
                t["source_mode"] == "public-web"
                and t["arm"] in arms
                and D(t["cap_usd"])
                == (CAPS["v1"] if t["arm"] == "v1" else ADAPTIVE_CAPS[registration])
                for t in plan["tickets"]
            ),
            "Invalid continuation",
        )
    else:
        raise ValueError("Unregistered validation panel")
    protocol = work.parent / "dec14-validation" / filename
    require(
        plan["n"] == expected
        and protocol.is_file()
        and not protocol.parent.is_symlink()
        and not protocol.is_symlink()
        and digest(protocol.read_bytes()) == plan["protocol"],
        "Unverified development protocol",
    )
    tickets = plan["tickets"]
    paired = {(t["question"], t["cutoff"], t["arm"]) for t in tickets}
    if registration in PAIRED:
        ceiling = prior + min(
            limit, development_available(prior, held, D(plan["credit_floor"]))
        )
    else:
        ceiling = min(
            OPENING + LIMIT - held,
            screen_spend.PROJECT_LIMIT - screen_spend.CONTINGENCY - held,
            prior + D(plan["credit_floor"]) - screen_spend.CONTINGENCY - held,
            prior + limit,
        )
    require(
        D(plan["protected"])
        == held
        == fresh_spend.RETAINED
        + sum(
            (
                failed.maximum
                for idx, (_, failed) in SERVICE_STOPS.items()
                if idx < expected
            ),
            D(0),
        )
        and len(tickets) == len(paired) == len(arms) * tickets_per_arm
        and len({(q, d) for q, d, _ in paired}) == tickets_per_arm
        and {arm for _, _, arm in paired} == arms
        and prior + allocation == D(plan["ceiling_including_new_spend"]) == ceiling
        and allocation == limit,
        "Unfunded or unpaired validation",
    )


def reconcile(prior, root, seen):
    """Reprice every call and reject previously observed IDs, orphan files and changed closes."""
    path = root / NAME
    work = root.parent / "dec14-astra"
    require(
        prior == OPENING
        and seen
        and path.is_dir()
        and not path.is_symlink()
        and not work.is_symlink(),
        "Missing development history",
    )
    authority = pinned(work / "authority.json", AUTHORITY)
    require(
        D(authority["cap"]) == LIMIT
        and D(authority["settled_opening"]) == prior
        and authority["id"] == NAME
        and D(authority["retained_prior"]) == fresh_spend.RETAINED
        and D(authority["observed_credits"]) >= LIMIT,
        "Changed funding terms",
    )
    require(
        CLOSED
        and {f"wave-{n:02d}" for n in range(1, len(CLOSED) + 1)}
        == {d.name for d in path.iterdir()},
        "Missing or additional Astra development batch",
    )
    previous = AUTHORITY
    retained = D(0)
    for n, seal in enumerate(CLOSED, 1):
        folder = path / f"wave-{n:02d}"
        require(folder.is_dir() and not folder.is_symlink(), "Invalid panel folder")
        close = pinned(folder / "close.json", seal)
        pinned(folder / "journal.json", seal)
        plan = pinned(folder / "registration.json", close["registration"])
        pinned(work / f"freeze-{n:02d}.json", close["registration"])
        pinned(work / f"cases-{n:02d}.json", plan["cases"])
        pinned(work / f"directions-{n:02d}.json", plan["criteria_seal"])
        tickets = plan["tickets"]
        protected = fresh_spend.RETAINED + retained
        assigned = sum(D(t["cap_usd"]) for t in tickets)
        if n >= 5:
            _validation_funding(
                work, close["registration"], plan, prior, protected, assigned
            )
        require(
            close["closed"]
            and not close["pending"]
            and not close.get("stop")
            and not close.get("unattempted")
            and not D(close["reserved"])
            and plan["previous"] == previous
            and plan["pool"] == AUTHORITY
            and plan["n"] == n
            and D(plan["opening"]) == prior
            and len(tickets) == len(close["rows"])
            and {t["case"] for t in tickets} == close["rows"].keys()
            and D(plan["prior_upper_bound"]) == protected
            and prior + protected + assigned <= OPENING + LIMIT,
            "Incomplete, unfunded or overlapping development panel",
        )
        _continuation(folder, close, work, n)
        if n in SERVICE_STOPS:
            stopped, failed = SERVICE_STOPS[n]
            require(
                close.get("retained_ticket") == failed.case
                and D(close["retained_usd"]) == failed.maximum
                and failed.case in close["rows"]
                and close["previous_stop"] == stopped
                and close["registration"] == failed.registration,
                "Missing service reservation",
            )
            retained += failed.maximum
        else:
            require(
                not close.get("retained_usd") and not close.get("retained_ticket"),
                "Unexpected service reservation",
            )
        prior += _audit(folder, close, plan, seen)
        require(
            D(close["lifetime"]) == prior
            and prior + retained + fresh_spend.RETAINED <= OPENING + LIMIT,
            "Invalid lifetime exposure",
        )
        previous = seal
    require(retained == RETAINED, "Missing development hold")
    return prior, retained
