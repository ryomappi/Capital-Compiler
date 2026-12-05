# Capital Compiler

Steel Street の倉庫ロボット案件を使い、契約と入金の照合、月次回収額と返済明細の計算、入金遅延モデルの比較と採用を試すローカルデモです。開発 Issue の実行履歴も同じ画面に表示します。

## デモを起動する

Python 3.11 以降を使います。財務計算、手入力のモデル比較、監視画面は標準ライブラリで動きます。

```sh
python3 -m backend serve
```

端末に表示される `http://127.0.0.1:8765` を開きます。**案件レビュー**で債権とシナリオ別の月次明細を表示します。**実行モニター**から比較を作成できます。固定した合成実績に対し、現行の２か月設定の月次平均絶対誤差は15万円です。１か月候補は０円で承認待ちになり、３か月候補は15万円で棄却されます。承認した候補はデモの計算に適用され、**版を戻す**で直前の版を復元できます。

```sh
python3 -m backend review --output /tmp/warehouse-review.json
python3 -m backend factory enqueue --delay-months 1
python3 -m backend worker --once
python3 -m backend show RUN_ID
```

`serve` はワーカーも起動します。別プロセスのワーカーを監視する場合は `serve --no-worker` を使います。実行記録は `~/.local/state/capital-compiler/state.sqlite3` に保存します。`XDG_STATE_HOME` を設定している場合はその下に保存します。先頭の `--db FILE` で別の実行記録を指定できます。

## GitHub Issue を実行する

Git とログイン済みの GitHub CLI、Codex CLI を使います。対象 Issue に受け入れ条件と検証方法を記載し、`factory-ready` ラベルを付けます。ランナーは登録時の Issue 本文と基準コミットを保存します。

```sh
python3 -m backend dev enqueue OWNER/REPO ISSUE_NUMBER --path frontend
python3 -m backend worker --once
python3 -m backend dev publish RUN_ID
python3 -m backend worker --once
python3 -m backend dev refresh RUN_ID
```

`dev publish` または登録時の `--publish` が、その実行のドラフト PR 作成を許可します。GitHub のマージはレビュー後に行います。開発は `~/worktrees/<repository-name>/factory-issue-<number>` で実行します。`--path` は複数指定でき、変更範囲が重ならない開発実行を２件まで並行処理します。指定を省略した開発実行は、ほかの開発実行と順番に処理します。前件のコードが必要な Issue は、前件を基準ブランチに取り込んだ後に登録します。

停止と再試行は実行画面、または `stop RUN_ID` と `retry RUN_ID` から行えます。再試行では、記録済みの worktree、候補コミット、PR を照合して続行します。CI は記録した候補コミットの結果を表示します。

## 検証範囲

初版は単一通貨の合成データ、固定払い契約、遅延月数の調整を対象にします。採用と復元はデモのモデル版に適用します。合成実績によるモデル比較は、比較と承認の動作を検証するためのものです。

```sh
python3 -m unittest discover -s tests -v
node --check frontend/app.js
```
