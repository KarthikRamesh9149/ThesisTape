"""Reasoning aids derived solely from a question. A channel is a hypothesis to test, never evidence."""

import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Channel:
    compare: str
    first_effect: str
    second_effect: str
    check_against: str
    discriminator: str


DRIVERS = {
    "ownership": Channel(
        "Share change and denominator across comparable filing windows",
        "A position change can shift voting influence or trading liquidity",
        "Influence matters for the next financing or control decision only if material",
        "Price drift, index rebalancing, new shares or a stale filing",
        "Updated shares outstanding and same-holder share counts",
    ),
    "insiders": Channel(
        "Net open-market trades versus holdings retained and prior activity",
        "Distinguish discretionary selling from exercises or tax settlement",
        "Only a material pattern plus operating evidence supports a change to the earnings view",
        "A scheduled plan, option expiry or diversification",
        "Next unscheduled transaction and operating update",
    ),
    "analysts": Channel(
        "Prior and new target, rating, horizon and contemporaneous estimate",
        "Isolate an earnings revision from a change in the valuation multiple",
        "A lower target can coexist with better operating cash flow",
        "Different horizons, rates, sector repricing or a stale consensus",
        "Comparable forecast revision or issuer results against the stated driver",
    ),
    "clinical": Channel(
        "Endpoint, control, effect size and trial population versus regulatory requirement",
        "Evidence may change filing timing or the population eligible for treatment",
        "Delay or limited uptake can consume runway and increase financing needs",
        "Safety, manufacturing, reimbursement or a competing treatment",
        "Regulator milestone, reimbursed patient volume or reported cash burn",
    ),
    "transactions": Channel(
        "Cash, contingent payments, control rights, deadlines and remaining conditions",
        "A cleared condition can narrow execution risk without guaranteeing settlement",
        "Financing capacity, concessions or competing uses of cash can change bargaining power",
        "Conditional debt, separate jurisdictions, governance veto or competing bid",
        "Signed terms, committed funding conditions or the next regulator decision",
    ),
    "policy": Channel(
        "Latest vintage versus prior reading and policy guidance on the same basis",
        "Tighter credit, policy or a demand shock can change activity with a lag",
        "Hiring and price responses can alter the next policy decision or real income",
        "Supply, composition, base effects or an offsetting policy response",
        "Next like-for-like inflation, employment, credit or demand release",
    ),
    "trade": Channel(
        "Effective duty and eligible import base versus prior rate and exempt goods",
        "Exposure depends on inventory, contracts and supplier pass-through",
        "Margins, demand or substitution may alter investment and competitor share",
        "Front-loading, exemptions, FX or retaliation",
        "Effective customs decision, landed cost and volume after inventories turn",
    ),
    "recovery": Channel(
        "Realisable assets less senior claims and costs, divided by same-date shares",
        "Asset haircuts change creditor recovery before residual equity",
        "Refinancing or a forced sale can move the equity outcome disproportionately",
        "Printed book value ignores disposal discounts and resolution costs",
        "Asset sale prices, creditor priority or a binding restructuring plan",
    ),
    "financing": Channel(
        "Usable cash and operating cash flow against maturities, interest and covenants",
        "Refinancing changes cash interest or dilution",
        "Weaker headroom can crowd out investment or distributions",
        "Undrawn commitments may be conditional or maturities may be extended",
        "Debt renewal terms, covenant headroom and free cash flow",
    ),
    "performance": Channel(
        "Same-period segment and group changes with consistent GAAP or adjusted definitions",
        "Price, volume and mix may move sales differently from margin",
        "Conversion through costs and working capital affects cash available for reinvestment",
        "FX, release timing, one-offs, restocking or a margin mix shift",
        "Next segment volumes, realised margin or cash conversion versus guidance",
    ),
    "markets": Channel(
        "Same-window excess move versus peers and a pre-event price or expectation",
        "Distinguish a change in expected cash flows from the discount rate",
        "A valuation shift may affect financing or capital allocation only through a named channel",
        "Common market exposure, liquidity or a simultaneous announcement",
        "Relative pricing and a new operating or policy observation",
    ),
    "supply": Channel(
        "Shipments, effective capacity, inventory and unit cost on comparable periods",
        "Supply shifts reach realised prices only as orders, inventories and hedges reset",
        "Contribution margin and capital returns may prompt a competitor response",
        "Production delays, contracts, stockpiling or weaker end demand",
        "Utilisation, deliveries, inventory and realised spreads",
    ),
    "adoption": Channel(
        "Eligible customers versus signed, deployed and paying users",
        "Rollout timing and conversion determine incremental revenue",
        "Support cost, cannibalisation and imitation determine durable margin",
        "Pilots, subsidies or migration from an existing offering",
        "Renewals, paid usage or disclosed incremental economics",
    ),
    "governance": Channel(
        "Mandate and effective dates against the previous strategy and constraints",
        "An appointment changes decision rights before it changes operations",
        "A capital or execution decision may alter returns with a lag",
        "Continuity, board restrictions or a pre-existing programme",
        "First binding decision and subsequent spending or delivery milestone",
    ),
    "regulation": Channel(
        "Applicable rule, stage, scope and effective date against the prior regime",
        "The order may delay entry, change compliance cost or narrow permissible terms",
        "Competitor response and pass-through determine the eventual cash impact",
        "Appeal, exemption, deferred enforcement or a different jurisdiction",
        "Docket event, implementation notice or disclosed expense",
    ),
    "orders": Channel(
        "Accepted orders versus recognised sales and the start-of-period backlog",
        "Order timing and backlog conversion can decouple demand from current shipments",
        "Production slots and mix affect later utilisation, cash collection and margin",
        "Cancellations, acceptance timing or prior backlog can dominate new orders",
        "Dated delivery guidance, customer acceptance or a backlog revision",
    ),
    "fiscal": Channel(
        "Proposed tax base, spending offsets and start date against enacted policy",
        "Disposable income and borrowing needs can move in different directions",
        "A consumption response or bond repricing could change the fiscal path",
        "Behavioural offsets, implementation lag or monetary response",
        "Final terms, cash receipts and same-vintage issuance revisions",
    ),
    "property": Channel(
        "Payments relative to income and inventory relative to transactions",
        "Rate pressure can cut turnover before sellers lower prices",
        "Changes in rents or refinancing costs can affect collateral and new supply",
        "Local inventory, concessions, insurance costs or borrowers locked into lower rates",
        "New listings, cancellations, completed transactions and arrears",
    ),
    "competition": Channel(
        "Customer segment, delivered cost, substitutes and share versus a peer",
        "A change in price or capacity can divert orders",
        "Rival investment, discounting or channel responses can erode that gain",
        "Market growth, a temporary shortage or differences in product mix",
        "Realised pricing and share on a stable market definition",
    ),
    "currency": Channel(
        "Currency pair direction, prior range, rate differential and dated catalyst",
        "A change in expected relative rates can reprice the currency",
        "Hedge resets or import costs can feed through to margins or inflation",
        "Risk sentiment, intervention, repatriation or a crowded position",
        "Rate repricing and sustained moves after the next data release",
    ),
    "operations": Channel(
        "Baseline, decision date, directly affected units and realistic alternative",
        "The earliest binding constraint determines the size and timing of the change",
        "Follow its effect on a named stakeholder's cash flow or next decision",
        "A competing event, an offset, a timing mismatch or a different base",
        "Next dated observation that would separate the competing explanations",
    ),
}

# Narrow patterns take precedence over incidental words like "share" or "price".
# These complement the document-oriented lenses. They do not alter evidence rank.
SIGNALS = {
    "orders": r"backlogs?|bookings?|order intake|order book|book.to.bill|contract (?:wins?|renewals?|extensions?)|extension of .{1,32}contract",
    "currency": r"foreign exchange|currency pair|[A-Z]{3}/[A-Z]{3}|exchange rates?|forex",
    "fiscal": r"fiscal (?:deficit|surplus|policy|consolidation|stimulus|spending)|tax (?:hikes?|cuts?|package)|budget (?:announcement|proposal|deficit)",
    "property": r"mortgages?|homebuyers?|rents?|REITs?|housing|real estate|residential",
    "transactions": r"buyouts?|(?:majority|controlling) stake|tender offer|takeover|privati[sz]ation|merger|divest\w*|buying .{1,26}assets",
    "recovery": r"insolvency|bankruptcy|liquidation|wind.down",
    "policy": r"PMIs?|consumer sentiment|cash rate|policy rate|rate (?:decision|path|hikes?)|central bank|monetary policy|FOMC",
    "trade": r"tariffs?|customs duty|trade (?:deal|war)|import duties",
    "clinical": r"trial results?|clinical|drug approv\w*",
    "insiders": r"insider (?:buy\w*|sell\w*|purchases?|sales?|trad\w*)",
    "financing": r"cash runway|covenants?|capital rais\w*|rights (?:issues?|offering)|refinanc\w*|maturities|IPO",
    "ownership": r"institutional (?:flows?|reshuffl\w*|change\w*|rotati\w*)|equity concentration|13[fdg]|shares outstanding",
    "supply": r"mine|refiner\w*|output|throughput|fleet|shipping|operating capacity",
    "regulation": r"oversight|antitrust|enforcement|permit\w*|sanctions?",
    "analysts": r"price targets?|analyst (?:rating|forecast|consensus)|broker (?:action|target)",
    "performance": r"gross margin|operating profit|income statement|revenue growth|quarterly sales|same.store",
    "markets": r"(?:relative |out|under)performance|alpha|indices|index|investor returns?|stock move|relative strength",
    "competition": r"compet\w*|market share|rivals?|substitut\w*|market position\w*|strategic shifts?|market leaders?",
}


def channels(question, labels):
    """Prioritize narrow economic questions, then additional document leads."""
    matched = [
        key
        for key, pattern in SIGNALS.items()
        if re.search(rf"\b(?:{pattern})\b", question, re.IGNORECASE)
    ]
    keys = [k for k in dict.fromkeys([*matched, *labels]) if k in DRIVERS]
    return {k: asdict(DRIVERS[k]) for k in keys or ["operations"]}


def hypotheses(question, labels):
    """Limit context and avoid treating candidate effects as default conclusions."""
    tests = list(channels(question, labels).items())
    return dict(tests[:2])
