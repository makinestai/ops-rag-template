# サンプルデータ

このディレクトリには、テンプレートの動作確認用のサンプルデータが入っています。**すべて架空のデータ**で、個人情報・実在企業情報は含まれていません。

## 構成

| ファイル | 件数 | 内容 |
|---|---|---|
| `sample_faqs.jsonl` | 8 | 情シス FAQ（パスワード / VPN / Slack / 退職 / 紛失 / SaaS / MFA / トラブルシュート） |
| `sample_policies/hr_policy.md` | 1 | 人事規則（有給 / 慶弔 / 副業 / リモート / 育休） |
| `sample_policies/expense_policy.md` | 1 | 経費規則（出張 / 交際 / 立替 / 接待 / 領収書） |
| `sample_policies/it_security_policy.md` | 1 | 情シスセキュリティ規則（パスワード / デバイス / データ取扱） |
| `sample_manuals/vpn_setup_guide.pdf` | 1 | VPN セットアップガイド（図表入り、Claude 生成） |
| `sample_manuals/expense_workflow.pdf` | 1 | 経費精算ワークフロー（フロー入り、Claude 生成） |
| `sample_manuals/onboarding_checklist.pdf` | 1 | 入社オンボーディングチェックリスト（オープンライセンスのテンプレ流用） |

## 架空企業の設定

サンプルデータは**「Sample Corp」**という架空の中堅企業を想定しています。

- 社員数：300 名規模
- 業種：BtoB の SaaS / IT サービス（架空）
- 拠点：東京本社 + リモートワーク併用
- 使用ツール：Google Workspace / Slack / Notion / ServiceNow / Jira（架空の利用環境）

## 個人情報・実在企業情報ゼロ宣言

- 個人名はすべて架空（Faker による生成 or Claude による生成）
- 企業名はすべて「Sample Corp」または架空のベンダー名
- メールアドレスは `@example.com` ドメインのみ使用
- 電話番号・郵便番号は架空

実在の人物・企業との一致は偶然です。

## サンプルデータの再生成

```bash
# Claude API を使って生成（コスト ~¥10-30）
python scripts/generate_sample_data.py --faq-count 8 --lang ja

# Claude API なしで生成（テンプレートだけで、コスト ¥0）
python scripts/generate_sample_data.py --no-claude
```

詳細は `../scripts/README.md` を参照。

## ライセンス

`sample_manuals/onboarding_checklist.pdf` のみ、元のオープンライセンスを継承します（`sample_manuals/CREDITS.md` 参照）。他のサンプルデータはこのリポジトリの MIT License 下で配布されます。
