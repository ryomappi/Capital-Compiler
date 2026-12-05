"""Read submitted evidence, keeping the location of each extracted value."""

import csv
import hashlib
import io
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


MAX_FILE = 4 * 1024 * 1024
TITLES = {
    "contract": "顧客契約", "bom": "製造・設置原価", "credit": "信用・収支資料",
    "fleet": "稼働台帳", "acceptance": "検収記録", "security": "担保・保守資料",
}
FIELDS = {
    "contract": {
        "customer": ("顧客名", "text"), "signed": ("署名済み", "bool"),
        "commercial": ("商用契約", "bool"), "assignable": ("債権譲渡可", "bool"),
        "termination_protected": ("中途解約保護", "bool"), "units": ("契約台数", "count"),
        "months": ("残存契約月数", "term"), "hardware": ("月額ハード料金（1台・USD）", "money"),
        "service": ("月額サービス料金（1台・USD）", "money"),
    },
    "credit": {
        "customer": ("顧客名", "text"), "current_assets": ("顧客流動資産（USD）", "money"),
        "current_liabilities": ("顧客流動負債（USD）", "money"), "overdue_days": ("最大延滞日数", "days"),
        "cash_equity": ("OEM自己資金（USD）", "money"), "monthly_opex": ("月次運営費（USD）", "money"),
        "concentration": ("OEM売上に占める顧客比率（%）", "pct"),
    },
    "security": {
        "first_lien": ("第一順位担保を確認", "bool"), "continuity": ("ソフトウェア・保守継続策あり", "bool"),
        "recovery": ("撤去・再配置計画あり", "bool"), "clear_title": ("対象債権の既存担保なし・解除済み", "bool"),
    },
}
TABLES = {
    "bom": {"category": "category", "item": "text", "quantity": "count", "unit_cost": "money"},
    "fleet": {"unit_id": "text", "site": "text", "uptime_pct": "pct", "utilization_pct": "pct"},
    "acceptance": {"unit_id": "text", "customer": "text", "accepted_on": "date"},
}


def required_documents(program):
    return ["contract", "bom" if program == "build" else "acceptance", "fleet", "credit", "security"]


def number(value, *, scale=1, maximum, minimum=0):
    raw = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,4})?", raw):
        raise ValueError("半角の数値を入力してください。")
    try:
        scaled = Decimal(raw) * scale
    except InvalidOperation as exc:
        raise ValueError("数値の形式を確認してください。") from exc
    if scaled != scaled.to_integral_value() or not minimum <= scaled <= maximum:
        raise ValueError("数値の範囲または小数桁数を確認してください。")
    return int(scaled)


def short_text(value, limit=160):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or any(ord(c) < 32 for c in value.strip()):
        raise ValueError(f"1〜{limit}文字のテキストを入力してください。")
    return value.strip()


def normalized(value, kind):
    if kind == "money":
        return number(value, scale=100, maximum=10**13)
    if kind == "pct":
        return number(value, scale=100, maximum=10000)
    if kind in {"count", "term", "days"}:
        return number(value, maximum={"count": 1000000, "term": 240, "days": 36500}[kind],
                      minimum=0 if kind == "days" else 1)
    if kind == "bool":
        normalized_value = str(value).lower().strip()
        if normalized_value in ("true", "yes", "はい", "あり"):
            return True
        if normalized_value in ("false", "no", "いいえ", "なし"):
            return False
        raise ValueError("true / false または はい / いいえ を指定してください。")
    if kind == "date":
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError as exc:
            raise ValueError("日付は YYYY-MM-DD で指定してください。") from exc
    if kind == "category" and value not in ("robot", "equipment", "installation"):
        raise ValueError("category は robot、equipment、installation のいずれかです。")
    return short_text(value)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"{key} が重複しています。")
        result[key] = value
    return result


def _pages(raw, suffix):
    if suffix != ".pdf":
        try:
            return [raw.decode("utf-8-sig")]
        except UnicodeDecodeError as exc:
            raise ValueError("テキスト・CSV・JSON は UTF-8 で保存してください。") from exc
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF取込には pypdf が必要です。uv sync を実行してください。") from exc
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted or len(reader.pages) > 120:
            raise ValueError("暗号化されていない120ページ以内のPDFを選んでください。")
        return [page.extract_text() or "" for page in reader.pages]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDFを読み取れませんでした。ファイル形式を確認してください。") from exc


def _table(kind, text):
    schema = TABLES[kind]
    reader = csv.DictReader(io.StringIO(text), strict=True)
    if not reader.fieldnames or set(reader.fieldnames) != set(schema) or len(reader.fieldnames) != len(schema):
        raise ValueError("必要なCSV列は " + ", ".join(schema) + " です。")
    rows, ids = [], set()
    for record in reader:
        if len(rows) >= 10000:
            raise ValueError("台帳は10,000行以内で登録してください。")
        if None in record or any(v is None for v in record.values()):
            raise ValueError(f"CSV {reader.line_num} 行目の列数を確認してください。")
        try:
            row = {key: normalized(record[key].strip(), value_type) for key, value_type in schema.items()}
        except ValueError as exc:
            raise ValueError(f"CSV {reader.line_num} 行目 · {exc}") from exc
        if "unit_id" in row:
            if row["unit_id"] in ids:
                raise ValueError(f"CSV {reader.line_num} 行目の機体IDが重複しています。")
            ids.add(row["unit_id"])
        rows.append(row)
    if not rows:
        raise ValueError("CSVに明細を1行以上入力してください。")
    return rows, f"CSV 2–{reader.line_num} 行"


def parse_document(kind, name, raw):
    if not isinstance(kind, str) or kind not in TITLES:
        raise ValueError("資料区分を選択してください。")
    name = short_text(name, 150)
    if Path(name).name != name or "\\" in name:
        raise ValueError("ファイル名を確認してください。")
    if not 0 < len(raw) <= MAX_FILE:
        raise ValueError("1ファイルあたり1バイト〜4 MiBで登録してください。")
    suffix = Path(name).suffix.lower()
    formats = {".csv"} if kind in TABLES else {".json", ".txt", ".md", ".pdf"}
    if suffix not in formats:
        raise ValueError(f"{TITLES[kind]} は {' / '.join(sorted(formats))} に対応しています。")
    pages = _pages(raw, suffix)
    if sum(map(len, pages)) > 2_000_000:
        raise ValueError("抽出した本文が長すぎます。関連箇所に絞ってください。")
    doc = {"kind": kind, "name": name, "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw),
           "pages": pages, "facts": {}, "locations": {}, "rows": []}
    if kind in TABLES:
        try:
            doc["rows"], doc["locations"]["rows"] = _table(kind, pages[0])
        except csv.Error as exc:
            raise ValueError("CSVの区切り・引用符を確認してください。") from exc
        return doc

    schema = FIELDS[kind]
    aliases = {key: key for key in schema} | {label: key for key, (label, _) in schema.items()}

    def add(label, value, where):
        key = aliases.get(label)
        if key is None or value is None or value == "":
            return
        if key in doc["facts"]:
            raise ValueError(f"{label} の記載が複数あります。採用値を1つにまとめてください。")
        try:
            doc["facts"][key] = normalized(value, schema[key][1])
        except ValueError as exc:
            raise ValueError(f"{where} · {label} · {exc}") from exc
        doc["locations"][key] = where

    if suffix == ".json":
        data = json.loads(pages[0], object_pairs_hook=_unique_object, parse_float=str)
        if not isinstance(data, dict):
            raise ValueError("JSONは項目名と値のオブジェクトで指定してください。")
        unknown = set(data) - aliases.keys()
        if unknown:
            raise ValueError("未定義の項目があります。 " + ", ".join(sorted(unknown))[:150])
        for key, value in data.items():
            add(key, value, f"/{key}")
    else:
        for page_no, page in enumerate(pages, 1):
            for line_no, line in enumerate(page.splitlines(), 1):
                match = re.fullmatch(r"\s*([^:：=]{1,80})[:：=]\s*(.*?)\s*", line)
                if match:
                    where = f"p.{page_no} · {line_no} 行" if suffix == ".pdf" else f"{line_no} 行"
                    add(match[1].strip(), match[2], where)
    return doc
