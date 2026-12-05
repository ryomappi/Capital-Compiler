"""Compile an investor's natural-language requirements into a reviewable screen."""

import json
import threading
import re
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from .app_server import run_turn
from .evidence import short_text
from .market import SECTORS


def draft(text, current):
    text = short_text(text, 2000)
    numeric = {
        k: {"type": "number"}
        for k in ("min_rate", "max_amount", "min_util", "min_margin")
    }
    properties = dict(numeric, sector={"type": "string", "enum": ["すべて", *SECTORS]})
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }
    prompt = (
        "Translate only the investor's explicit screening requirements into these fields. "
        "Keep existing values for unspecified fields. Rates and margins are percent, max_amount is USD. "
        "min_util is fleet utilization; min_margin is operating margin. Do not invent requirements. "
        "Return a JSON object conforming to the supplied schema. Current criteria and investor request:\n"
        + json.dumps({"current": current, "request": text}, ensure_ascii=False)
    )
    with TemporaryDirectory(prefix="cc-mandate-") as tmp:
        answer = run_turn(
            Path(tmp),
            prompt,
            cancel=threading.Event(),
            emit=lambda *_: None,
            output_schema=schema,
            timeout=90,
        )
    result = json.loads(answer)
    if (
        not isinstance(result, dict)
        or set(result) != set(properties)
        or result["sector"] not in properties["sector"]["enum"]
        or any(
            type(result[k]) not in (int, float) or not 0 <= result[k] <= 100
            for k in ("min_rate", "min_util", "min_margin")
        )
        or type(result["max_amount"]) not in (int, float)
        or not 1 <= result["max_amount"] <= 10**12
        or result["max_amount"] % 1
    ):
        raise ValueError("抽出した条件を検証できませんでした。")
    # Preserve explicit percentage floors when the model omits one of several criteria.
    normalized = unicodedata.normalize("NFKC", text)
    labels = {
        "min_rate": r"提示年率|年率|金利",
        "min_util": r"設備利用率|利用率|稼働率",
        "min_margin": r"営業利益率|利益率",
    }
    for key, label in labels.items():
        pattern = rf"(?:{label})(?:の下限|の最低値)?[はがを:＝=\s]*(\d+(?:\.\d+)?)\s*%\s*(?:以上|を下限)"
        specified = {float(v) for v in re.findall(pattern, normalized)}
        if specified:
            if len(specified) != 1 or max(specified) > 100:
                raise ValueError(
                    "同じ指標に異なる条件が含まれています。数値条件を確認してください。"
                )
            result[key] = specified.pop()
    result["max_amount"] = int(result["max_amount"])
    return result
