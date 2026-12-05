# CapitalCompiler

**The Financial Infrastructure for Physical AI.** ロボットの顧客契約・運用実績をもとに案件を発見し、収益性を比較し、投資後も追跡するローカルWebアプリです。

## 起動

```sh
uv sync --locked
uv run python -m backend serve
```

[CapitalCompilerを開く](http://127.0.0.1:8840)。Python 3.11以降に対応しています。初回は架空の5案件と過去12か月の月次台帳を生成します。空の環境は `uv run python -m backend --db .capital/live.sqlite3 serve --empty --port 8841` で作れます。案件・原資料・監視実績・投資記録は指定したSQLite DBに残ります。

## 使い方

1. **Deal discovery** で企業名や用途を絞り込みます。**資産比較**から機種ごとの利用率・利益率・1台当たり営業キャッシュフローを確認できます。**投資条件**は資金提供者別に保存します。
2. **Company workspace → 案件を登録**で調達条件・契約顧客・資産情報を入力します。**資料室**に信用・契約・稼働・担保資料を登録すると、バックグラウンドのSoftware Factoryが根拠を記録し審査メモを作成します。原資料付きZIP、JSON、Markdownを出力できます。設備導入融資と固定債権買取の入力例は `examples/` にあります。
3. 案件詳細で月次実績を登録し、3シナリオの営業CF・残存価値を比較できます。収入から運営費と保守費を引き、直近3観測を重み1・2・3で平均した1台当たりの金額に最新台数を掛けます。融資元利金や契約期間を考慮した別途の試算は**条件試算**にあります。
4. 投資家が**関心を表明**すると、企業の画面に金額とメモが届きます。企業が契約成立を記録すると、募集残高と投資家の**Portfolio**が更新されます。これは契約記録であり、実資金の送金・決済は外部で行います。
5. **Monitoring**で保存・投資した案件の利用率や利益率が基準を下回った月を確認できます。投資条件や実績が変わると再計算されます。画面は15秒ごとに更新します。

### 月次データの自動取込

DBと同じディレクトリの `inbox/` にUTF-8 CSVかJSONを配置します。下記のCSVまたは同じフィールドを持つ `{"rows":[...]}` を5秒ごとに取得します。金額はUSD、対象月は当月以前です。各行はフリート単位の1か月分の合計です。

```csv
deal_id,period,units,utilization,revenue,operating,maintenance
1,2026-12,60,81.5,105000,31000,6500
```

ファイルごとに一括で確定し、成功時は `.done`、無効なデータは `.rejected` と理由を保存します。同一実績の再送は重複計上されません。個別のロボットID、稼働率、検収結果は資料室の機体台帳で照合できます。

### Software Factory

**Software Factory**の受入検証で稼働中の審査ルールをテストできます。**資料室 → 原文から不足項目を補う**では、ログイン済みのCodex CLIを選ぶとPDF・テキストから引用付きで候補を抽出し、採用した値が次の審査に反映されます。構造化データの検証・金額計算・監視はローカル処理です。

**投資条件 → Codexで条件案を生成**では自然言語の投資方針を構造化し、確認後に保存すると案件マッチングと継続監視に適用します。

追加の審査システムを生成する開発ジョブには、対象コードを含むGitコミットとログイン済みのCodex CLIを使います。`examples/software-factory/dd-brief.json` と `dd-acceptance.json` が仕様・受入条件の例です。CLIで `dev enqueue-local`、`worker --once`、`dev verify` を実行できます。候補の開発と独立した期待値による検証を別工程として記録します。

### API と料金

`GET /api/v1/analytics?investor=1` は登録案件、月次履歴、資産価値・予測、投資条件との適合、警告をJSONで返します。返却時の金額は整数セント、年率・利用率はベーシスポイントです。利益率と投資条件のパーセントフィールドは百分率です。`POST /api/market/observations` は上記JSONを受け付けます。

**Settings**で分析利用料、投資後の監視料、API利用料を設定できます。成立手数料の試算は規制要件を確認した場合に有効にできます。料金の初期値はゼロで、自動請求・決済は行いません。

組織切替は信頼された単一端末で役割を試すためのものです。実在する企業を分離する認証・権限管理、外部公開を前提とした運用は対象外です。

## 検証

```sh
uv run python -m unittest discover -s tests -v
uv run python -m backend check-rules
```

審査エンジンと資料室は既存のCapital Compilerコードをこのプロジェクトに取り込んでいます。実案件・既存DB・認証情報は含まれません。

メインの工場写真は組み込みImageGenで生成しました。[公開用JPEG](public/assets/robot-arm.jpg)。生成プロンプトは以下です。

> A wide landscape editorial industrial photograph of a single industrial robotic manipulator at work, thick articulated arm in brushed pale metal with black corrugated cables, tool gripper angled down toward a precision assembly line. Side profile, major shoulder and two joints occupy the right two thirds, dark factory depth on the left. Atmospheric low-key deep forest green duotone with warm pale sage highlights, high contrast realistic film optics, subtle grain. Serious financial publication imagery, no humans, no lettering, no logos, no overlaid graphic elements. Landscape 3:2 crop.
