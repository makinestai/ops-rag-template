# Ops RAG Template - Makefile
#
# 中堅企業向け社内問い合わせ AI（情シス・人事・経費 + マルチモーダル PDF 図表検索）

.PHONY: help up down ingest evaluate evaluate-smoke evaluate-baseline evaluate-direct-baseline evaluate-dify evaluate-dify-baseline generate-data clean

PYTHON := $(shell test -f ../../.venv/bin/python && echo ../../.venv/bin/python || echo python)

# Dify セットアップは家全体で共有（dify_setup/ で構築済み）
# このテンプレ単独の docker-compose.yml は持たず、既存環境を再利用する
DIFY_START := bash ../../dify_setup/scripts/start.sh

help:
	@echo "Ops RAG Template — 中堅企業向け社内問い合わせ AI"
	@echo ""
	@echo "Available targets:"
	@echo "  make up                       - Dify 起動 (家全体の dify_setup/ を呼ぶ)"
	@echo "  make down                     - Dify 停止"
	@echo "  make ingest                   - サンプルデータを Knowledge に投入 (dry-run は --dry-run)"
	@echo "  make evaluate                 - direct + dify 両方の baseline を生成"
	@echo "  make evaluate-smoke           - 5 ケース スモーク評価 dify mode (~¥20)"
	@echo "  make evaluate-direct-baseline - A 段階 baseline (direct mode, 20 ケース, ~¥70-110)"
	@echo "  make evaluate-dify-baseline   - B 段階 baseline (dify mode, 20 ケース, ~¥80-130)"
	@echo "  make evaluate-dify            - dify mode サブセット 5 ケース評価 (~¥30)"
	@echo "  make generate-data            - サンプルデータ再生成 (v0.2 で実装予定)"
	@echo "  make clean                    - Dify データボリューム削除 (注意)"

up:
	@echo "[1/2] Dify 起動 ($(DIFY_START))..."
	@$(DIFY_START)
	@echo "[2/2] サンプルデータ投入..."
	$(PYTHON) scripts/ingest.py
	@echo ""
	@echo "✅ 起動完了！ 次は http://localhost で:"
	@echo "   1. 管理者アカウント作成 → モデルプロバイダーに Anthropic + OpenAI 登録"
	@echo "   2. dify/workflow.yml を DSL インポート → 公開 → アプリ API キーを .env に追記"

down:
	bash ../../dify_setup/scripts/stop.sh

ingest:
	$(PYTHON) scripts/ingest.py

evaluate: evaluate-direct-baseline evaluate-dify-baseline

evaluate-smoke:
	$(PYTHON) scripts/evaluate.py --mode dify --smoke

evaluate-baseline: evaluate-direct-baseline

evaluate-direct-baseline:
	$(PYTHON) scripts/evaluate.py --mode direct --limit 20 \
		--output evaluation/results/baseline_$$(date +%Y-%m)_direct.json

evaluate-dify:
	$(PYTHON) scripts/evaluate.py --mode dify --limit 5

evaluate-dify-baseline:
	$(PYTHON) scripts/evaluate.py --mode dify --limit 20 \
		--output evaluation/results/baseline_$$(date +%Y-%m)_dify.json

generate-data:
	@echo "⚠️  generate_sample_data.py は v0.2 で実装予定。"
	@echo "   現在は data/ 配下のサンプル (FAQ 8件 + 規則 3本 + マニュアル 3本) を直接使ってください。"

clean:
	@echo "⚠️  Dify の全データボリュームを削除します (Dify ユーザー / Knowledge / 会話履歴)"
	@echo "   このコマンドは家全体の Dify 環境に影響します。本当に必要な場合のみ実行してください。"
	@read -p "本当に削除しますか? (yes/no): " confirm; \
	if [ "$$confirm" = "yes" ]; then \
		cd ../../dify_setup && docker compose down -v; \
		echo "削除完了"; \
	else \
		echo "中止"; \
	fi
