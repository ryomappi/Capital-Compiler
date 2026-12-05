"""Marketplace, investment mandates and operating history in the diligence ledger."""

import csv
import io
import json
import math
from contextlib import closing
from datetime import date
from pathlib import Path

from .diligence import deal_terms
from .evidence import number, short_text
from .storage import Conflict, encode, now

SECTORS = ("物流", "製造", "サービス", "農業", "建設", "医療", "その他")
PROVIDERS = (
    "Private credit fund",
    "Asset manager",
    "Investment bank",
    "Leasing company",
    "Institutional investor",
)
DEFAULT_MANDATE = {
    "min_rate": 0,
    "max_amount": 100000000,
    "min_util": 70,
    "min_margin": 15,
    "sector": "すべて",
}
SAMPLE_PROFILES = [
    ("物流", "Atlas AMR-4", "米国", 60, 35000, 72, 0.10),
    ("物流", "Relay Sorter S2", "ドイツ", 24, 56000, 84, 0.14),
    ("物流", "ColdMove R3", "日本", 32, 26000, 60, 0.12),
    ("製造", "Forma Arm F1", "米国", 48, 47000, 72, 0.15),
    ("製造", "Kite Pick K2", "日本", 18, 32000, 60, 0.08),
]


def monthshift(period, offset):
    year, month = map(int, period.split("-"))
    index = year * 12 + month - 1 + offset
    return f"{index // 12:04}-{index % 12 + 1:02}"


def cents(value):
    return number(value, scale=100, maximum=10**14)


def profile(data):
    sector = data.get("sector")
    if sector not in SECTORS:
        raise ValueError("用途を選択してください。")
    return {
        "sector": sector,
        "model": short_text(data.get("model"), 80),
        "region": short_text(data.get("region"), 60),
        "units": number(data.get("units"), minimum=1, maximum=1000000),
        "unit_cost": cents(data.get("unit_cost")),
        "life": number(data.get("life"), minimum=1, maximum=360),
        "age": number(data.get("age", 0), maximum=600),
        "floor": number(data.get("floor", 10), scale=100, maximum=10000),
        "obsolescence": number(data.get("obsolescence", 10), scale=100, maximum=10000),
        "as_of": date.today().strftime("%Y-%m"),
    }


def observation(data):
    p = str(data.get("period", ""))
    try:
        valid = date.fromisoformat(p + "-01")
    except ValueError:
        raise ValueError("対象月は YYYY-MM 形式で入力してください。") from None
    if valid.strftime("%Y-%m") != p or valid > date.today():
        raise ValueError("当月以前の対象月を選択してください。")
    return {
        "period": p,
        "utilization": number(data.get("utilization"), scale=100, maximum=10000),
        "revenue": cents(data.get("revenue")),
        "operating": cents(data.get("operating")),
        "maintenance": cents(data.get("maintenance")),
        "units": number(data.get("units"), minimum=1, maximum=1000000),
    }


def analyse(asset, history):
    if not asset or not history:
        return None
    last = history[-1]
    net = last["revenue"] - last["operating"] - last["maintenance"]
    month = last["period"]
    # Anchor the run rate to actual receipts per unit. Recent observations carry greater weight.
    sample = history[-3:]
    weights = list(range(1, len(sample) + 1))

    def estimate(key):
        return round(
            sum(w * r[key] / r["units"] for w, r in zip(weights, sample))
            / sum(weights)
            * last["units"]
        )

    base, op, maintenance = [
        estimate(k) for k in ("revenue", "operating", "maintenance")
    ]
    y, m = map(int, month.split("-"))
    ay, am = map(int, asset["as_of"].split("-"))
    age = max(0, asset["age"] + (y - ay) * 12 + m - am)

    def value(after):
        remaining = max(0, 1 - (age + after) / asset["life"])
        floor = asset["floor"] / 10000
        physical = floor + (1 - floor) * remaining
        return round(
            last["units"]
            * asset["unit_cost"]
            * physical
            * (1 - asset["obsolescence"] / 10000) ** ((age + after) / 12)
        )

    scenarios = []
    for label, factor, cost_factor in [
        ("下振れ", 0.8, 1.15),
        ("標準", 1, 1),
        ("上振れ", 1.1, 1),
    ]:
        monthly = round(base * factor - op - maintenance * cost_factor)
        scenarios.append({"name": label, "monthly": monthly, "annual": monthly * 12})
    return {
        "period": month,
        "net": net,
        "per_unit": round(net / last["units"]),
        "margin": round(100 * net / last["revenue"], 1) if last["revenue"] else None,
        "residual": value(0),
        "residual_12m": value(12),
        "age": age,
        "scenarios": scenarios,
        "forecast": [
            {"period": monthshift(month, i), "net": scenarios[1]["monthly"]}
            for i in range(1, 13)
        ],
    }


class Market:
    def __init__(self, state):
        self.state = state
        with closing(state._connect()) as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS assets(deal_id INTEGER PRIMARY KEY REFERENCES deals(id), meta TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS reports(deal_id INTEGER REFERENCES deals(id), period TEXT, data TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY(deal_id,period));
              CREATE TABLE IF NOT EXISTS investors(id INTEGER PRIMARY KEY, name TEXT UNIQUE, kind TEXT NOT NULL, mandate TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS saved(investor INTEGER REFERENCES investors(id),deal_id INTEGER REFERENCES deals(id),PRIMARY KEY(investor,deal_id));
              CREATE TABLE IF NOT EXISTS interests(investor INTEGER REFERENCES investors(id),deal_id INTEGER REFERENCES deals(id),amount INTEGER NOT NULL,note TEXT NOT NULL,
                status TEXT NOT NULL,created TEXT NOT NULL,PRIMARY KEY(investor,deal_id));
              CREATE TABLE IF NOT EXISTS acknowledgments(investor INTEGER,alert TEXT,PRIMARY KEY(investor,alert));
              CREATE TABLE IF NOT EXISTS fees_config(id INTEGER PRIMARY KEY,config TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS usage(investor INTEGER,period TEXT,count INTEGER NOT NULL,PRIMARY KEY(investor,period));
            """)
        with state._write() as db:
            db.execute(
                "INSERT OR IGNORE INTO investors VALUES(1,?,?,?)",
                ("Northline Capital", PROVIDERS[0], encode(DEFAULT_MANDATE)),
            )
            db.execute(
                "INSERT OR IGNORE INTO fees_config VALUES(1,?)",
                (
                    encode(
                        {
                            "subscription": 0,
                            "monitoring": 0,
                            "api": 0,
                            "transaction_bps": 0,
                            "transaction_enabled": False,
                        }
                    ),
                ),
            )

    def seed(self):
        with self.state._write() as db:
            if db.execute(
                "SELECT 1 FROM workspace_meta WHERE key='market_seed'"
            ).fetchone():
                return
            ids = [
                r[0]
                for r in db.execute(
                    "SELECT id FROM deals WHERE demo=1 ORDER BY id LIMIT 5"
                )
            ]
            end = monthshift(date.today().strftime("%Y-%m"), -1)
            for i, (deal_id, tpl) in enumerate(zip(ids, SAMPLE_PROFILES)):
                sector, model, region, units, price, life, haircut = tpl
                asset = profile(
                    dict(
                        sector=sector,
                        model=model,
                        region=region,
                        units=units,
                        unit_cost=price,
                        life=life,
                        age=14 + i * 2,
                        obsolescence=round(haircut * 100),
                    )
                )
                db.execute("INSERT INTO assets VALUES(?,?)", (deal_id, encode(asset)))
                for n in range(12):
                    util = round(
                        72 + i * 1.4 + n * 1.05 + math.sin(n * 1.8 + i) * 2.4, 2
                    )
                    if i == 1 and n == 11:
                        util = 64.8
                    rev = round(units * (1950 + 240 * i) * util / 100)
                    row = observation(
                        dict(
                            period=monthshift(end, n - 11),
                            units=units,
                            utilization=util,
                            revenue=rev,
                            operating=round(rev * (0.29 + i * 0.01)),
                            maintenance=round(units * (110 + i * 16)),
                        )
                    )
                    self._record(db, deal_id, row, "デモ月次台帳")
            if ids:
                db.execute("INSERT INTO saved VALUES(1,?)", (ids[0],))
            if len(ids) > 1:
                d = self.state._deal(db, ids[1])
                db.execute(
                    "INSERT INTO interests VALUES(1,?,?,?,?,?)",
                    (
                        ids[1],
                        d["request_cents"],
                        "サンプルの投資記録",
                        "funded",
                        end + "-15",
                    ),
                )
            db.execute("INSERT INTO workspace_meta VALUES('market_seed','yes')")

    def create(self, data):
        terms, meta = deal_terms(data), profile(data)
        with self.state._write() as db:
            deal_id = self.state._add_deal(db, terms)
            db.execute("INSERT INTO assets VALUES(?,?)", (deal_id, encode(meta)))
        return {"id": deal_id}

    @staticmethod
    def _record(db, deal_id, row, source):
        encoded = encode(row)
        prior = db.execute(
            "SELECT data FROM reports WHERE deal_id=? AND period=?",
            (deal_id, row["period"]),
        ).fetchone()
        if prior and prior[0] != encoded:
            raise Conflict(f"{row['period']} の異なる実績が登録されています。")
        db.execute(
            "INSERT OR IGNORE INTO reports VALUES(?,?,?,?)",
            (deal_id, row["period"], encoded, source),
        )

    def ingest(self, data, source="手動入力"):
        rows = data.get("rows")
        if (
            not isinstance(rows, list)
            or not 1 <= len(rows) <= 10000
            or not all(isinstance(x, dict) for x in rows)
        ):
            raise ValueError("1〜10,000行の月次実績を指定してください。")
        with self.state._write() as db:
            for item in rows:
                deal_id = number(item.get("deal_id"), minimum=1, maximum=10**9)
                self.state._deal(db, deal_id)
                self._record(db, deal_id, observation(item), short_text(source, 200))
        return {"rows": len(rows)}

    def investor(self, db, i):
        row = db.execute("SELECT * FROM investors WHERE id=?", (i,)).fetchone()
        if row is None:
            raise KeyError(i)
        return dict(row) | {"mandate": json.loads(row["mandate"])}

    def change(self, action, data, i):
        if action == "create":
            return self.create(data)
        if action == "observations":
            return self.ingest(data)
        with self.state._write() as db:
            self.investor(db, i)
            if action == "investor":
                name, kind = short_text(data.get("name"), 80), data.get("kind")
                if kind not in PROVIDERS:
                    raise ValueError("資金提供者の種類を選択してください。")
                if db.execute(
                    "SELECT 1 FROM investors WHERE name=?", (name,)
                ).fetchone():
                    raise Conflict("同名の投資家が登録されています。")
                return {
                    "id": db.execute(
                        "INSERT INTO investors(name,kind,mandate) VALUES(?,?,?)",
                        (name, kind, encode(DEFAULT_MANDATE)),
                    ).lastrowid
                }
            if action == "mandate":
                result = {
                    key: number(data.get(key), scale=100, maximum=10000) / 100
                    for key in ("min_rate", "min_util", "min_margin")
                }
                result["max_amount"] = number(
                    data.get("max_amount"), minimum=1, maximum=10**12
                )
                result["sector"] = data.get("sector")
                if result["sector"] not in (*SECTORS, "すべて"):
                    raise ValueError("用途を選択してください。")
                db.execute(
                    "UPDATE investors SET mandate=? WHERE id=?", (encode(result), i)
                )
            elif action == "ack":
                db.execute(
                    "INSERT OR IGNORE INTO acknowledgments VALUES(?,?)",
                    (i, short_text(data.get("key"), 120)),
                )
            elif action == "fees":
                f = {
                    key: cents(data.get(key, 0))
                    for key in ("subscription", "monitoring", "api")
                }
                f["transaction_enabled"] = data.get("transaction_enabled") is True
                f["transaction_bps"] = number(
                    data.get("transaction_bps", 0), maximum=10000
                )
                db.execute("UPDATE fees_config SET config=? WHERE id=1", (encode(f),))
            else:
                did = number(data.get("deal_id"), minimum=1, maximum=10**9)
                deal = self.state._deal(db, did)
                if action == "watch":
                    if data.get("saved") is True:
                        db.execute("INSERT OR IGNORE INTO saved VALUES(?,?)", (i, did))
                    else:
                        db.execute(
                            "DELETE FROM saved WHERE investor=? AND deal_id=?", (i, did)
                        )
                elif action == "profile":
                    db.execute(
                        "INSERT OR REPLACE INTO assets VALUES(?,?)",
                        (did, encode(profile(data))),
                    )
                elif action in ("interest", "fund"):
                    committed = db.execute(
                        "SELECT COALESCE(SUM(amount),0) FROM interests WHERE deal_id=? AND status='funded'",
                        (did,),
                    ).fetchone()[0]
                    if action == "interest":
                        amount = cents(data.get("amount"))
                        if not 0 < amount <= deal["request_cents"] - committed:
                            raise ValueError(
                                "残りの募集額以内で金額を入力してください。"
                            )
                        note = short_text(data.get("note") or "関心表明", 500)
                        prior = db.execute(
                            "SELECT amount,note,status FROM interests WHERE investor=? AND deal_id=?",
                            (i, did),
                        ).fetchone()
                        if prior and tuple(prior) == (amount, note, "interested"):
                            return {"ok": True}
                        if prior:
                            raise Conflict("この投資家の関心表明は登録済みです。")
                        db.execute(
                            "INSERT INTO interests VALUES(?,?,?,?,?,?)",
                            (i, did, amount, note, "interested", now()),
                        )
                    else:
                        party = number(data.get("investor"), minimum=1, maximum=10**9)
                        row = db.execute(
                            "SELECT status,amount FROM interests WHERE investor=? AND deal_id=?",
                            (party, did),
                        ).fetchone()
                        if not row:
                            raise KeyError(party)
                        if row["status"] == "funded":
                            return {"ok": True}
                        if row["amount"] > deal["request_cents"] - committed:
                            raise Conflict("残りの募集額を超えています。")
                        db.execute(
                            "UPDATE interests SET status='funded',created=? WHERE investor=? AND deal_id=?",
                            (now(), party, did),
                        )
                else:
                    raise KeyError(action)
        return {"ok": True}

    def snapshot(self, i, *, metered=False):
        deals = self.state.list_deals()
        with self.state._write() as db:
            person = self.investor(db, i)
            mandate = person["mandate"]
            people = [
                dict(r)
                for r in db.execute("SELECT id,name,kind FROM investors ORDER BY id")
            ]
            profiles = {
                r[0]: json.loads(r[1]) for r in db.execute("SELECT * FROM assets")
            }
            histories = {}
            for r in db.execute("SELECT * FROM reports ORDER BY period"):
                histories.setdefault(r["deal_id"], []).append(
                    json.loads(r["data"]) | {"source": r["source"]}
                )
            saved = {
                r[0]
                for r in db.execute("SELECT deal_id FROM saved WHERE investor=?", (i,))
            }
            interests = [
                dict(r)
                for r in db.execute(
                    "SELECT t.*,p.name provider FROM interests t JOIN investors p ON p.id=t.investor ORDER BY created DESC"
                )
            ]
            seen = {
                r[0]
                for r in db.execute(
                    "SELECT alert FROM acknowledgments WHERE investor=?", (i,)
                )
            }
            alerts = []
            for d in deals:
                did = d["id"]
                a = profiles.get(did)
                h = histories.get(did, [])
                metrics = analyse(a, h)
                last = h[-1] if h else {}
                tickets = [r for r in interests if r["deal_id"] == did]
                funded = sum(t["amount"] for t in tickets if t["status"] == "funded")
                remaining = d["request_cents"] - funded
                matches = (
                    remaining > 0
                    and d["rate_bps"] >= mandate["min_rate"] * 100
                    and remaining <= mandate["max_amount"] * 100
                    and (
                        mandate["sector"] == "すべて"
                        or (a and a["sector"] == mandate["sector"])
                    )
                    and last.get("utilization", -1) >= mandate["min_util"] * 100
                    and metrics
                    and metrics["margin"] is not None
                    and metrics["margin"] >= mandate["min_margin"]
                )
                d.update(
                    asset=a,
                    history=h,
                    analysis=metrics,
                    saved=did in saved,
                    matched=bool(matches),
                    funded=funded,
                    remaining=remaining,
                    interest=next((t for t in tickets if t["investor"] == i), None),
                    interests=tickets,
                )
                if not (did in saved or d["interest"]):
                    continue
                previous = set()
                for r in h:
                    risks = {}
                    if r["utilization"] < mandate["min_util"] * 100:
                        risks["util"] = (
                            f"設備利用率 {r['utilization'] / 100:g}%（基準 {mandate['min_util']:g}%）"
                        )
                    if (
                        r["revenue"] == 0
                        or 100
                        * (r["revenue"] - r["operating"] - r["maintenance"])
                        / r["revenue"]
                        < mandate["min_margin"]
                    ):
                        risks["margin"] = "営業利益率が投資条件を下回りました"
                    for key in risks.keys() - previous:
                        aid = f"{did}/{r['period']}/{key}"
                        alerts.append(
                            {
                                "key": aid,
                                "deal_id": did,
                                "name": d["name"],
                                "period": r["period"],
                                "message": risks[key],
                                "read": aid in seen,
                            }
                        )
                    previous = set(risks)
            period = date.today().strftime("%Y-%m")
            if metered:
                db.execute(
                    "INSERT INTO usage VALUES(?,?,1) ON CONFLICT(investor,period) DO UPDATE SET count=count+1",
                    (i, period),
                )
            count = db.execute(
                "SELECT count FROM usage WHERE investor=? AND period=?", (i, period)
            ).fetchone()
            fees = json.loads(
                db.execute("SELECT config FROM fees_config WHERE id=1").fetchone()[0]
            )
            portfolio = [
                d
                for d in deals
                if d["interest"] and d["interest"]["status"] == "funded"
            ]
            bill = {
                "subscription": fees["subscription"],
                "monitoring": len(portfolio) * fees["monitoring"],
                "api": (count[0] if count else 0) * fees["api"],
                "transaction": sum(
                    d["interest"]["amount"] * fees["transaction_bps"] // 10000
                    for d in portfolio
                    if d["interest"]["created"].startswith(period)
                )
                if fees["transaction_enabled"]
                else 0,
            }
        return {
            "deals": deals,
            "investor": person,
            "investors": people,
            "sectors": SECTORS,
            "provider_types": PROVIDERS,
            "alerts": sorted(alerts, key=lambda a: a["period"], reverse=True),
            "fees": fees,
            "bill": bill,
            "period": period,
            "api_calls": count[0] if count else 0,
        }


def collect(market, stop):
    folder = market.state.path.parent / "inbox"
    folder.mkdir(exist_ok=True)
    while not stop.is_set():
        for p in sorted(folder.iterdir()):
            if (
                p.suffix.lower() not in (".csv", ".json")
                or not p.is_file()
                or p.is_symlink()
            ):
                continue
            try:
                if p.stat().st_size > 4 * 1024 * 1024:
                    raise ValueError("File exceeds 4 MiB")
                raw = p.read_text(encoding="utf-8-sig")
                payload = (
                    {"rows": list(csv.DictReader(io.StringIO(raw)))}
                    if p.suffix.lower() == ".csv"
                    else json.loads(raw)
                )
                if not isinstance(payload, dict):
                    raise ValueError("Expected a rows object")
                market.ingest(payload, p.name)
                p.rename(p.with_suffix(p.suffix + ".done"))
            except (ValueError, KeyError, OSError) as exc:
                if p.exists():
                    p.with_suffix(p.suffix + ".error.txt").write_text(str(exc))
                    p.rename(p.with_suffix(p.suffix + ".rejected"))
        stop.wait(5)
