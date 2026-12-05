"""Month-end cash flows. All persisted amounts are integer USD cents."""

from decimal import Decimal, ROUND_HALF_UP

D = Decimal


def cents(value):
    return int(D(value).to_integral_value(rounding=ROUND_HALF_UP))


def annuity_factor(rate_bps, months):
    rate = D(rate_bps) / 120000
    return (1 - (1 + rate) ** -months) / rate if rate else D(months)


def loan_schedule(principal, rate_bps, months):
    level = cents(D(principal) / annuity_factor(rate_bps, months))
    balance, schedule = principal, []
    for month in range(1, months + 1):
        interest = cents(D(balance) * rate_bps / 120000)
        amortization = balance if month == months else max(0, min(balance, level - interest))
        balance -= amortization
        schedule.append({"month": month, "principal": amortization, "interest": interest,
                         "payment": interest + amortization, "balance": balance})
    return schedule


def accepted_ids(deal, fleet, certificates):
    deployed = {row["unit_id"] for row in fleet}
    return deployed & {row["unit_id"] for row in certificates if row["customer"].casefold() == deal["customer"].casefold()
                       and row["accepted_on"] <= deal["as_of"]}


def calculate(deal, contract, credit, bom, policy, accepted=0):
    is_build = deal["program"] == "build"
    units, months = contract.get("units"), contract.get("months")
    hardware = units * contract["hardware"] if units and "hardware" in contract else None
    service = units * contract["service"] if units and "service" in contract else None
    result = {"monthly_hardware": hardware, "monthly_service": service, "contract_months": months,
              "units": units, "scenarios": [], "schedule": []}
    if is_build:
        if bom:
            cost = sum(row["quantity"] * row["unit_cost"] for row in bom)
            result.update(cost=cost, max_advance=cost * policy["max_ltc_bps"] // 10000,
                          own_funds=max(0, cost - deal["request_cents"]))
        schedule = loan_schedule(deal["request_cents"], deal["rate_bps"], deal["tenor"])
        payment = schedule[0]["payment"]
        peak = max(row["payment"] for row in schedule)
        result.update(schedule=schedule, payment=payment, peak_payment=peak,
                      total_interest=sum(row["interest"] for row in schedule))
        if hardware is None or service is None or "monthly_opex" not in credit:
            return result
        for name, haircut in policy["scenarios"].items():
            receipts = (hardware + service) * (10000 - haircut) // 10000
            available = receipts - credit["monthly_opex"]
            result["scenarios"].append({"name": name, "haircut_bps": haircut, "receipts": receipts,
                                        "available": available, "net": available - peak,
                                        "dscr_bps": available * 10000 // peak if peak else None})
    elif hardware is not None and months:
        factor = annuity_factor(deal["rate_bps"], months)
        for name, haircut in policy["scenarios"].items():
            receipts = hardware * (10000 - haircut) // 10000
            purchase = cents(receipts * factor)
            deferred = cents(D(purchase) * deal["holdback_bps"] / 10000)
            result["scenarios"].append({"name": name, "haircut_bps": haircut, "receipts": receipts,
                                        "purchase": purchase, "deferred": deferred, "upfront": purchase - deferred})
        base = next(row for row in result["scenarios"] if row["name"] == "base")
        accepted_value = cents(min(accepted, units) * contract["hardware"] * factor)
        accepted_holdback = cents(D(accepted_value) * deal["holdback_bps"] / 10000)
        result.update(remaining_payments=hardware * months, purchase=base["purchase"],
                      deferred=base["deferred"], upfront=base["upfront"], accepted_units=accepted,
                      accepted_upfront=accepted_value - accepted_holdback)
    return result
