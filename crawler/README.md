# crawler

## setup
```sh
# install
pip install -e .
# Use a new dedicated directory for local testing.
git clone --depth=1 --no-tags https://github.com/key-moon/ac-predictor-data.git ../ac-predictor-data-test
export REPOSITORY_PATH="$(cd ../ac-predictor-data-test && pwd)"
# login by your atcoder account
ac-predictor-crawler login
```
## usage

### 自動更新（日本時間）

Cloudflare Worker が GitHub Actions の [crawler](https://github.com/key-moon/ac-predictor/actions/workflows/crawler.yaml) を起動します。

時刻・曜日・大会の選択は [schedule.mjs](../ops/cloudflare-cron/schedule.mjs) で判定します。Worker は10分ごとに起動し、処理があるときだけ Actions を呼びます。

- Rated 大会の開始5時間前から終了直前まで、毎時10分と40分に `prepare-contests` を実行します。24時間を超える Heuristic 大会は毎時10分だけです。同時刻の対象は一括で渡します。
- 結果同期は毎日09時の `sync-results` 1回です。大会一覧を更新し、終了済みの Rated 大会を対象にします。日曜から金曜は未取得分だけを取得します（`use_cached_results: true`）。土曜は保存済みの分も含めて全件を再取得します（`use_cached_results: false`）。
- どちらも取得後に Algorithm と Heuristic の ratings を計算します。取得失敗時は大会ごとに最大3回試行し、失敗が続けばその実行では公開しません。過去の APerf は変更しません。
- データの書き込みは checkout から公開確認まで共通キューで直列化します。runner は変更を commit して master に push します。履歴を深くしたり強制 push したりしないでください。

### 障害時の確認

1. Worker の scheduledAt と workflow_run_id を Actions の実行に対応付けます。skipped は起動対象なしです。
2. Run crawler の終了値と対象大会を確認します。処理済みの枠はスキップし、Healthchecks には実行した処理の成否を送ります。全件再取得の成否は日次・週次の両方に送ります。
3. APerf は data_sha の Pages 成功と公開 JSON の内容一致を Verify Pages and public APerf で確認します。失敗時は対象大会だけを指定して再実行できます。Run workflow で prepare-contests を選び、contest に大会 ID（複数はカンマ区切り、空欄なら開始5時間前から終了までの大会）を入力し、scheduled_at は空欄にします。
4. 切り戻し時は実行中と待機中の書き込みを確認し、対象のコード変更を revert します。Worker のみを戻す際も Actions の入力形式と起動元の重複に注意してください。データ履歴は戻しません。

### 手動で更新（ローカル）
```sh
# コンテスト一覧の差分更新
ac-predictor-crawler contests
# コンテスト一覧の更新
ac-predictor-crawler contests --refresh
# 順位表を更新
ac-predictor-crawler standings [contestScreenName]
# 成績表を更新
ac-predictor-crawler results [contestScreenName]
# aperfs を計算して更新（ローカルの成績表を使用）
ac-predictor-crawler aperfs --use-results-cache [contestScreenName]
# 全員の rating を計算して更新（ローカルの成績表を使用）
ac-predictor-crawler ratings --use-results-cache [contestType]
```
