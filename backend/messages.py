"""Translate messages from the frozen acceptance verifier at product boundaries."""

import re


_ACCEPTANCE_ERRORS = {
    "受け入れ条件は 1 MiB 以下で指定してください。": "Keep the acceptance file at or below 1 MiB.",
    "受け入れ条件は 1〜12 件の配列で指定してください。": "Provide an array of 1 to 12 acceptance checks.",
    "受け入れ条件に未対応の項目があります。": "An acceptance check contains an unsupported field.",
    "検証ごとに異なる名前を指定してください。": "Give each check a unique name of 1 to 100 characters.",
    "検証対象のコミット SHA を確認してください。": "Provide a valid commit SHA for verification.",
    "登録時の検証器または受け入れ条件と一致しません。": "The verifier or acceptance conditions differ from the recorded version.",
    "受け入れ検証を停止しました。": "Acceptance verification stopped.",
}
_CHECK_ERRORS = {
    "Python モジュール名を確認してください。": "provide a valid Python module name.",
    "args は文字列の配列で指定してください。": "provide args as an array of strings.",
    "fixtures には JSON ファイル名を指定してください。": "use JSON filenames as fixture keys.",
    "expected には / で始まる JSON のパスを指定してください。": "use JSON paths starting with / in expected.",
    "expected または error を指定してください。": "provide expected values or an error message.",
    "error は期待する標準エラー出力の一部を指定してください。": "provide expected values or a nonempty error substring.",
}


def english_error(error: Exception) -> str:
    message = str(error)
    if message in _ACCEPTANCE_ERRORS:
        return _ACCEPTANCE_ERRORS[message]
    prefix = "候補コミットを検証用に展開できません: "
    if message.startswith(prefix):
        return "Unable to extract the candidate commit: " + message.removeprefix(prefix)
    missing = re.fullmatch(r"(.+) の引数 (.+) に対応する fixture がありません。", message, flags=re.DOTALL)
    if missing:
        return f"{missing[1]}: no fixture matches the argument {missing[2]}."
    name, _, detail = message.rpartition(" の ")
    if detail in _CHECK_ERRORS:
        return f"{name}: {_CHECK_ERRORS[detail]}"
    return message
