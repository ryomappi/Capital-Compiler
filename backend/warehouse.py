"""Deterministic review of a synthetic, single-currency fixed-payment deal."""

from __future__ import annotations

import calendar
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from fractions import Fraction


SCENARIOS = ("base", "downside", "severe")
PRIORITIES = ("fees", "senior_interest", "senior_principal", "junior_interest", "junior_principal")
MAX_MINOR = 2**53 - 1


@dataclass(frozen=True)
class Contract:
    version: int
    rights_confirmed: bool
    evidence_ref: str


@dataclass(frozen=True)
class Invoice:
    contract_id: str
    issued_on: date
    due_on: date
    amount: int
    evidence_ref: str


@dataclass(frozen=True)
class CashEvent:
    source: str
    event_id: str
    invoice_id: str
    received_on: date
    recorded_on: date
    amount: int
    evidence_ref: str

    def trace(self) -> dict:
        return {
            "source": self.source,
            "event_id": self.event_id,
            "invoice_id": self.invoice_id,
            "received_on": self.received_on.isoformat(),
            "recorded_on": self.recorded_on.isoformat(),
            "amount_minor": self.amount,
            "evidence_ref": self.evidence_ref,
        }


def _object(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def _records(record: dict, name: str) -> list[dict]:
    values = record.get(name)
    if not isinstance(values, list):
        raise ValueError(f"{name} must be an array")
    return [_object(value, f"{name} entry") for value in values]


def _text(record: dict, name: str) -> str:
    value = record.get(name)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be a nonempty string without surrounding whitespace")
    return value


def _minor(record: dict, name: str, *, minimum: int = 0) -> int:
    value = record.get(name)
    if type(value) is not int or not minimum <= value <= MAX_MINOR:
        raise ValueError(f"{name} must be an integer from {minimum} to {MAX_MINOR}")
    return value


def _date(record: dict, name: str) -> date:
    value = _text(record, name)
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{name} must be an ISO date")
    return parsed


def _month(value: date) -> int:
    return value.year * 12 + value.month - 1


def _month_label(value: int) -> str:
    year, offset = divmod(value, 12)
    return f"{year:04d}-{offset + 1:02d}"


def _digest(value: object) -> str:
    try:
        serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    except (TypeError, ValueError) as exc:
        raise ValueError("the case must contain valid UTF-8 JSON values") from exc


def _contracts(document: dict) -> dict[str, Contract]:
    contracts = {}
    for row in _records(document, "contracts"):
        contract_id = _text(row, "contract_id")
        confirmed = row.get("rights_confirmed")
        if type(confirmed) is not bool:
            raise ValueError(f"rights_confirmed must be boolean for {contract_id}")
        if contract_id in contracts:
            raise ValueError(f"duplicate contract {contract_id}")
        contracts[contract_id] = Contract(
            _minor(row, "version", minimum=1), confirmed, _text(row, "evidence_ref")
        )
    return contracts


def _invoices(document: dict, contracts: dict[str, Contract]) -> dict[str, Invoice]:
    invoices = {}
    for row in _records(document, "invoices"):
        invoice_id = _text(row, "invoice_id")
        contract_id = _text(row, "contract_id")
        if contract_id not in contracts:
            raise ValueError(f"invoice {invoice_id} refers to an unknown contract")
        if invoice_id in invoices:
            raise ValueError(f"duplicate invoice {invoice_id}")
        issued_on = _date(row, "issued_on")
        due_on = _date(row, "due_on")
        if due_on < issued_on:
            raise ValueError(f"invoice {invoice_id} is due before it was issued")
        invoices[invoice_id] = Invoice(
            contract_id, issued_on, due_on, _minor(row, "amount_minor", minimum=1),
            _text(row, "evidence_ref"),
        )
    return invoices


def _cash_events(document: dict, invoices: dict[str, Invoice]) -> list[CashEvent]:
    events = {}
    for row in _records(document, "cash_events"):
        event = CashEvent(
            _text(row, "source"), _text(row, "event_id"), _text(row, "invoice_id"),
            _date(row, "received_on"), _date(row, "recorded_on"),
            _minor(row, "amount_minor", minimum=1), _text(row, "evidence_ref"),
        )
        if event.invoice_id not in invoices:
            raise ValueError(f"cash event {event.event_id} refers to an unknown invoice")
        if event.recorded_on < event.received_on:
            raise ValueError(f"cash event {event.event_id} was recorded before receipt")
        key = (event.source, event.event_id)
        if key in events and events[key] != event:
            raise ValueError(f"conflicting cash event {event.source}/{event.event_id}")
        events[key] = event
    return [events[key] for key in sorted(events)]


def _scenario_assumptions(document: dict, invoices: dict[str, Invoice]) -> dict:
    scenarios = _object(document.get("scenarios"), "scenarios")
    if set(scenarios) != set(SCENARIOS):
        raise ValueError("scenarios must contain base, downside and severe")
    assumptions = {}
    for scenario in SCENARIOS:
        row = _object(scenarios[scenario], scenario)
        invoice_sets = []
        for key in ("delayed_invoice_ids", "loss_invoice_ids"):
            values = row.get(key)
            if not isinstance(values, list) or any(
                not isinstance(value, str) or value not in invoices for value in values
            ):
                raise ValueError(f"{scenario} {key} must reference known invoices")
            invoice_sets.append(set(values))
        delayed, lost = invoice_sets
        if delayed & lost or (scenario == "base" and (delayed or lost)):
            raise ValueError(f"{scenario} contains incompatible assumptions")
        assumptions[scenario] = (delayed, lost)
    return assumptions


def _schedule(plan: dict) -> dict[int, dict[str, int]]:
    schedule = {}
    for row in _records(plan, "schedule"):
        period = _text(row, "period")
        month = _month(_date({"date": period + "-01"}, "date"))
        if month in schedule:
            raise ValueError(f"duplicate schedule period {period}")
        schedule[month] = {priority: _minor(row, priority + "_minor") for priority in PRIORITIES}
    periods = sorted(schedule)
    if not periods or periods != list(range(periods[0], periods[-1] + 1)):
        raise ValueError("the schedule must contain consecutive months")
    return {period: schedule[period] for period in periods}


def _snapshot(
    as_of: date, contracts: dict[str, Contract], invoices: dict[str, Invoice], events: list[CashEvent]
) -> dict:
    known = {invoice_id: invoice for invoice_id, invoice in invoices.items() if invoice.issued_on <= as_of}
    applied = defaultdict(int)
    visible_cash = []
    for event in events:
        if event.recorded_on <= as_of and event.invoice_id in known:
            applied[event.invoice_id] += event.amount
            if applied[event.invoice_id] > invoices[event.invoice_id].amount:
                raise ValueError(f"cash allocations exceed invoice {event.invoice_id}")
            visible_cash.append(event.trace())

    receivables = []
    for invoice_id, invoice in sorted(known.items()):
        contract = contracts[invoice.contract_id]
        receivables.append({
            "invoice_id": invoice_id,
            "contract_id": invoice.contract_id,
            "contract_version": contract.version,
            "eligible": contract.rights_confirmed,
            "exclusion_reason": None if contract.rights_confirmed else "rights_unconfirmed",
            "issued_on": invoice.issued_on.isoformat(),
            "due_on": invoice.due_on.isoformat(),
            "invoice_minor": invoice.amount,
            "allocated_minor": applied[invoice_id],
            "outstanding_minor": invoice.amount - applied[invoice_id],
            "invoice_evidence_ref": invoice.evidence_ref,
            "contract_evidence_ref": contract.evidence_ref,
        })
    snapshot = {"as_of": as_of.isoformat(), "receivables": receivables, "cash_events": visible_cash}
    return {"snapshot_id": _digest(snapshot), **snapshot}


def _collect(
    snapshot: dict, invoices: dict[str, Invoice], as_of: date, periods: tuple[int, ...],
    delayed: set[str], lost: set[str], delay_months: int,
) -> tuple[dict, dict, int, int]:
    actual = defaultdict(list)
    projected = defaultdict(list)
    eligible = {row["invoice_id"]: row for row in snapshot["receivables"] if row["eligible"]}
    for event in snapshot["cash_events"]:
        if event["invoice_id"] in eligible:
            actual[_month(date.fromisoformat(event["received_on"]))].append(dict(event))

    current_month = _month(as_of)
    if as_of.day == calendar.monthrange(as_of.year, as_of.month)[1]:
        current_month += 1
    after_horizon = 0
    assumed_loss = 0
    for invoice_id, receivable in eligible.items():
        amount = receivable["outstanding_minor"]
        if not amount:
            continue
        if invoice_id in lost:
            assumed_loss += amount
            continue
        due_month = _month(invoices[invoice_id].due_on)
        expected_month = due_month
        if invoice_id in delayed:
            expected_month += delay_months
        expected_month = max(periods[0], current_month, expected_month)
        if expected_month > periods[-1]:
            after_horizon += amount
            continue
        projected[expected_month].append({
            "invoice_id": invoice_id,
            "amount_minor": amount,
            "evidence_ref": receivable["invoice_evidence_ref"],
        })
    return actual, projected, after_horizon, assumed_loss


def _pay(available: int, arrears: dict[int, int]) -> tuple[int, int]:
    paid = 0
    for period in tuple(arrears):
        portion = min(available, arrears[period])
        paid += portion
        available -= portion
        arrears[period] -= portion
        if arrears[period] == 0:
            del arrears[period]
        if available == 0:
            break
    return available, paid


def _waterfall(
    schedule: dict[int, dict[str, int]], actual: dict, projected: dict, reserve: int, target: int
) -> list[dict]:
    arrears: dict[str, dict[int, int]] = {priority: {} for priority in PRIORITIES}
    rows = []
    maturity = max(schedule)
    for period, due in schedule.items():
        actual_rows = actual.get(period, [])
        projected_rows = projected.get(period, [])
        actual_amount = sum(event["amount_minor"] for event in actual_rows)
        projected_amount = sum(invoice["amount_minor"] for invoice in projected_rows)
        collections = actual_amount + projected_amount
        cash = collections
        reserve_start = reserve
        reserve_draw = 0
        paid = {}
        for priority, contracted in due.items():
            if contracted:
                arrears[priority][period] = contracted
        for priority, bucket in arrears.items():
            if priority == "senior_interest" and not arrears["fees"]:
                senior_due = sum(bucket.values()) + sum(arrears["senior_principal"].values())
                reserve_draw = min(reserve, max(0, senior_due - cash))
                reserve -= reserve_draw
                cash += reserve_draw
            cash, paid[priority] = _pay(cash, bucket)

        reserve_funding = min(cash, max(0, target - reserve))
        reserve += reserve_funding
        residual = cash - reserve_funding
        release = 0
        if period == maturity and not any(arrears.values()):
            release = reserve
            reserve = 0

        scheduled_debt = sum(due.values()) - due["fees"]
        dscr = round(float(Fraction(collections - due["fees"], scheduled_debt)), 6) if scheduled_debt else None
        outstanding = {priority: sum(bucket.values()) for priority, bucket in arrears.items()}
        rows.append({
            "period": _month_label(period),
            "collections_minor": collections,
            "actual_collections_minor": actual_amount,
            "projected_collections_minor": projected_amount,
            "cash_events": actual_rows,
            "forecast_sources": projected_rows,
            "reserve_opening_minor": reserve_start,
            "reserve_draw_minor": reserve_draw,
            "fees_paid_minor": paid["fees"],
            "senior_paid_minor": paid["senior_interest"] + paid["senior_principal"],
            "junior_paid_minor": paid["junior_interest"] + paid["junior_principal"],
            "reserve_funding_minor": reserve_funding,
            "residual_minor": residual,
            "reserve_release_minor": release,
            "senior_unpaid_minor": outstanding["senior_interest"] + outstanding["senior_principal"],
            "junior_unpaid_minor": outstanding["junior_interest"] + outstanding["junior_principal"],
            "reserve_ending_minor": reserve,
            "maturity_principal_loss_minor": (
                outstanding["senior_principal"] + outstanding["junior_principal"]
                if period == maturity else 0
            ),
            "scheduled_minor": dict(due),
            "paid_minor": paid,
            "arrears_by_due_period_minor": {
                priority: {_month_label(month): amount for month, amount in bucket.items()}
                for priority, bucket in arrears.items() if bucket
            },
            "dscr": dscr,
        })
    return rows


def review_case(document: dict, delay_months: int = 2) -> dict:
    """Return an as-of review package with reproducible scenario and waterfall rows."""
    document = _object(document, "case")
    if type(delay_months) is not int or not 1 <= delay_months <= 3:
        raise ValueError("delay_months must be an integer from 1 to 3")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    if document.get("currency") != "JPY":
        raise ValueError("this review supports JPY")
    case_id = _text(document, "case_id")
    as_of = _date(document, "as_of")
    contracts = _contracts(document)
    invoices = _invoices(document, contracts)
    events = _cash_events(document, invoices)
    assumptions = _scenario_assumptions(document, invoices)
    plan = _object(document.get("waterfall"), "waterfall")
    schedule = _schedule(plan)
    reserve = _minor(plan, "opening_reserve_minor")
    target = _minor(plan, "reserve_target_minor")

    snapshot = _snapshot(as_of, contracts, invoices, events)
    scenarios = []
    for scenario_id, (delayed, lost) in assumptions.items():
        actual, projected, after_horizon, assumed_loss = _collect(
            snapshot, invoices, as_of, tuple(schedule), delayed, lost, delay_months
        )
        scenarios.append({
            "scenario_id": scenario_id,
            "rows": _waterfall(schedule, actual, projected, reserve, target),
            "collections_after_horizon_minor": after_horizon,
            "assumed_loss_minor": assumed_loss,
        })
    result = {
        "schema_version": 1,
        "case_id": case_id,
        "currency": "JPY",
        "as_of": as_of.isoformat(),
        "input_hash": _digest(document),
        "delay_months": delay_months,
        "asset_snapshot": snapshot,
        "scenarios": scenarios,
    }
    return {**result, "package_hash": _digest(result)}
