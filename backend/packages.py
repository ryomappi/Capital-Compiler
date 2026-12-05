"""Portable case packages and explicitly synthetic examples."""

import base64
import json
from copy import deepcopy

from .diligence import ROOT, deal_terms
from .evidence import parse_document, required_documents


def parse_files(files):
    if not isinstance(files, list) or len(files) > 6:
        raise ValueError("資料を6件以内のリストで指定してください。")
    parsed = []
    for file in files:
        if not isinstance(file, dict):
            raise ValueError("各資料に kind、name、text または base64 を指定してください。")
        if isinstance(file.get("text"), str) and "base64" not in file:
            raw = file["text"].encode()
        elif isinstance(file.get("base64"), str) and "text" not in file:
            raw = base64.b64decode(file["base64"], validate=True)
        else:
            raise ValueError("ファイル本文を text または base64 の一方で指定してください。")
        parsed.append((parse_document(file.get("kind"), file.get("name"), raw), raw))
    return parsed


def package(data):
    if not isinstance(data, dict) or not isinstance(data.get("terms"), dict):
        raise ValueError("案件パッケージには terms と documents が必要です。")
    terms = deal_terms(data["terms"])
    docs = parse_files(data.get("documents"))
    kinds = [doc["kind"] for doc, _ in docs]
    if len(kinds) != len(set(kinds)) or set(kinds) - set(required_documents(terms["program"])):
        raise ValueError("資料の区分または重複を確認してください。")
    return {"terms": data["terms"], "documents": docs}


def example(program):
    if program not in ("build", "stream"):
        raise KeyError(program)
    return json.loads((ROOT / "examples" / f"{program}.json").read_text())


def demo_packages():
    build, stream = example("build"), example("stream")
    pending = deepcopy(stream)
    pending["terms"].update(name="Strata Motion", project="冷蔵倉庫の自動搬送設備", requested=640000)
    pending["documents"] = [f for f in pending["documents"] if f["kind"] not in ("credit", "acceptance")]
    tight = deepcopy(build)
    tight["terms"].update(name="Forma Systems", project="製造ライン向け組立ロボット", requested=1850000)
    intake = {"terms": build["terms"] | {"name": "Kite Robotics", "project": "新設倉庫のピッキング設備", "requested": 480000},
              "documents": []}
    return [dict(package(item), run=bool(item["documents"])) for item in (build, stream, pending, tight, intake)]
