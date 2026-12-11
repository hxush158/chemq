# ChemQ
# 前置依赖只有两个：Docker Desktop、uv。
# psql 走容器（不需要本机装 PostgreSQL 客户端），Python 走 uv（不需要动系统 Python）。

SHELL := /bin/bash

DSN        ?= postgresql://postgres:chemq@localhost:5432/chemq
DSN_RO     ?= postgresql://chemq_ro_login:chemq@localhost:5432/chemq
PSQL       ?= docker compose exec -T db psql
# 领域包：domains/$(DOMAIN)/。传给造数、标准答案、语义层目录这几个脚本；
# Python 服务本身读 .env 里的 CHEMQ_DOMAIN（默认 chem）。两边要一致。
DOMAIN     ?= chem
DOMAIN_DIR := domains/$(DOMAIN)
QUERY_ENV = CHEMQ_DOMAIN="$(DOMAIN)" CHEMQ_PG_DSN_READONLY="$(DSN_RO)"

# NZ 包默认走 DuckDB 服务库；DIALECT=snowflake 换成 Snowflake（账号、私钥等从 .env 读）
DIALECT    ?=
ifeq ($(DOMAIN),nz_power)
ifeq ($(DIALECT),snowflake)
QUERY_ENV += CHEMQ_SQL_DIALECT=snowflake
else
QUERY_ENV += CHEMQ_SQL_DIALECT=duckdb CHEMQ_DUCKDB_PATH="$(CURDIR)/domains/nz_power/data/serving.duckdb"
endif
endif

# SQL 文件的路径。默认是容器内的挂载点（docker-compose.yml 把 domains/chem/data/ 挂到了这里）。
# 如果你把 PSQL 改成本机 psql，把 SQLDIR 一起改成 $(DOMAIN_DIR)/data
SQLDIR     ?= /docker-entrypoint-initdb.d
PY         ?= uv run --quiet --no-project --with pyyaml python
# nz-power-pipeline 仓库（NZ 领域包的指标字典从这里同步）
NZ_REPO    ?= $(HOME)/Projects/nz-power-pipeline

.PHONY: help doctor doctor-w1 up down logs seed cases golden catalog reset psql sql \
        install install-db install-rag install-agent install-all mcp agent agent-c ingest ingest-dry test eval eval-dry eval-rag eval-kb critic-lab runs-kb agg agg-vs runs lint clean duckdb-serve sync-nz-metrics check-nz-metrics test-snowflake cross-check review-golden eval-router

help:            ## 显示所有命令
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "};{printf "  \033[36m%-11s\033[0m %s\n",$$1,$$2}'

doctor-w1:       ## W1 体检：不需要 Docker / 数据库，能跑就能开始第一周
	@echo "--- W1 只需要这三样 ---"
	@command -v uv >/dev/null && echo "  ✓ uv      $$(uv --version)" \
		|| echo "  ✗ uv        未安装 -> curl -LsSf https://astral.sh/uv/install.sh | sh"
	@test -d ai/.venv && echo "  ✓ ai/.venv 已创建" || echo "  ✗ ai/.venv  未创建 -> make install"
	@test -f .env && grep -q "^CHEMQ_ANTHROPIC_API_KEY=sk-" .env 2>/dev/null \
		&& echo "  ✓ .env    API key 已填" \
		|| echo "  ✗ .env      未填 API key -> cp .env.example .env 然后填 CHEMQ_ANTHROPIC_API_KEY"
	@cd ai && uv run --quiet python -c "import chemq, yaml, anthropic, sqlglot; print('  ✓ 依赖    chemq 包可导入')" \
		2>/dev/null || echo "  ✗ 依赖      装得不全 -> make install"
	@echo ""
	@echo "  以上全绿就可以开始 W1：make test && make eval-dry && make eval WEEK=1"
	@echo "  W1 不碰数据库，Docker 装不上也不影响。"

doctor:          ## 完整体检（含数据库）—— W2 起用这个
	@echo "--- 依赖检查 ---"
	@command -v docker >/dev/null && echo "  ✓ docker  $$(docker --version)" \
		|| echo "  ✗ docker    未安装 -> https://www.docker.com/products/docker-desktop/"
	@docker info >/dev/null 2>&1 && echo "  ✓ docker 守护进程已在运行" \
		|| echo "  ! Docker 不可用 —— W1 不受影响；W2 起需要数据库，见 docs/03-no-docker.md"
	@command -v uv >/dev/null && echo "  ✓ uv      $$(uv --version)" \
		|| echo "  ✗ uv        未安装 -> curl -LsSf https://astral.sh/uv/install.sh | sh"
	@command -v make >/dev/null && echo "  ✓ make    $$(make --version | head -1)" \
		|| echo "  ✗ make      未安装 -> xcode-select --install"
	@test -f .env && echo "  ✓ .env    已创建" \
		|| echo "  ✗ .env      未创建 -> cp .env.example .env 然后填 API key"
	@echo "--- 数据库 ---"
	@$(PSQL) "$(DSN)" -tAc "select '  ✓ 可连接，chem schema 有 '||count(*)||' 张表/视图' \
		from information_schema.tables where table_schema='chem'" 2>/dev/null \
		|| echo "  ✗ 连不上数据库 -> make up"

up:              ## 起数据库（首次会自动建表并导入数据，约 30 秒）
	docker compose up -d --wait
	@echo "✓ 数据库就绪。首次启动已自动执行 domains/chem/data/01→04，可直接 make doctor 验证"

down:            ## 停数据库（数据保留在 volume 里）
	docker compose down

logs:            ## 看数据库日志 —— 起不来时看这里
	docker compose logs -f db

seed:            ## 重建数据 + 重算评测集标准答案（改了 domains/chem/data/seed.yaml 之后跑）
	$(PY) $(DOMAIN_DIR)/data/gen_seed.py > $(DOMAIN_DIR)/data/02_seed.sql
	$(PSQL) "$(DSN)" -v ON_ERROR_STOP=1 -q \
		-f $(SQLDIR)/01_schema.sql \
		-f $(SQLDIR)/02_seed.sql \
		-f $(SQLDIR)/03_semantic_views.sql \
		-f $(SQLDIR)/04_roles.sql
	$(MAKE) golden catalog
	@echo "✓ 数据、评测集标准答案、语义层目录已重建（知识库被清空了，记得 make ingest）"

cases:           ## 列出评测题（一题一行）  用法: make cases  或  make cases SET=holdout
	@CHEMQ_DOMAIN="$(DOMAIN)" $(PY) ai/evals/list_cases.py "$(SET)"

golden:          ## 只重算评测集标准答案（领域包 eval/ 下的 golden + holdout），不动数据库数据
	@if [ -n "$(DIALECT)" ]; then echo "标准答案只用领域包的主方言生成（不传 DIALECT）；其他引擎用跨引擎比对核对"; exit 1; fi
	$(QUERY_ENV) uv run --project ai --extra db --quiet python ai/evals/build_golden.py

catalog:         ## 只重新生成语义层目录 + 数据覆盖区间
	$(QUERY_ENV) uv run --project ai --extra db --quiet python scripts/build_catalog.py

cross-check:     ## 跨引擎比对：标准答案（主方言生成）和另一个引擎的结果逐行比对  用法: make cross-check DOMAIN=nz_power DIALECT=snowflake
	@if [ -z "$(DIALECT)" ]; then echo "要指定和主方言比对的引擎：make cross-check DOMAIN=nz_power DIALECT=snowflake"; exit 1; fi
	$(QUERY_ENV) uv run --project ai --extra db --quiet python ai/evals/compare_engine.py

review-golden:   ## 生成 golden 题的口径送审表（题目、算法说明、标准答案前 5 行；不含参考 SQL 和 holdout）  用法: make review-golden DOMAIN=nz_power
	CHEMQ_DOMAIN="$(DOMAIN)" uv run --project ai --quiet python ai/evals/review_golden.py

reset:           ## 连 volume 一起删掉重来（数据全没，慎用）
	docker compose down -v
	$(MAKE) up

psql:            ## 用只读账号进 psql —— 手写 SQL 验证你的想法
	$(PSQL) "$(DSN_RO)"

sql:             ## 跑一条 SQL  用法: make sql Q="select * from chem.v_monthly_summary"
	@$(PSQL) "$(DSN_RO)" -P pager=off -c "set search_path=chem,public; $$Q"

install:         ## 装最小依赖（W1 够用，不含数据库/Agent SDK）
	cd ai && uv sync --extra dev
	@echo "✓ 解释器在 ai/.venv/bin/python —— VS Code 里 Cmd+Shift+P > Python: Select Interpreter 选它"

install-db:      ## 加装数据库依赖（W2 起）
	cd ai && uv sync --extra dev --extra db

install-rag:     ## 加装 RAG 依赖（W3 起：数据库 + boto3[crt]）
	cd ai && uv sync --extra dev --extra db --extra aws

install-agent:   ## 加装 Agent 依赖（W4 起：数据库 + boto3 + claude-agent-sdk + mcp）
	cd ai && uv sync --extra dev --extra db --extra aws --extra agent

agent:           ## 用 Agent SDK 回答一个问题并打印调用过程  用法: make agent Q="上个月哪个装置单位能耗最高"
	cd ai && uv run python -m chemq.agents "$$Q"

agent-c:         ## 破坏实验 C：不限制自带工具，只靠 hook 拦  用法: make agent-c Q="..."
	cd ai && CHEMQ_AGENT_EXPERIMENT_C=1 uv run python -m chemq.agents "$$Q"

mcp:             ## 前台跑 MCP server（stdio，一般由 Claude Code 拉起，手动跑只用来看能不能启动）
	cd ai && uv run python -m chemq.mcp_server

install-all:     ## 全装（W4 起：Agent SDK / MCP / FastAPI / boto3）
	cd ai && uv sync --all-extras

ingest-dry:      ## 只切块看结果，不调 AWS、不写库
	cd ai && uv run python -m chemq.ingest --dry

ingest:          ## 知识文档写进库（先 aws login --profile chemq；make seed 之后要重跑）
	cd ai && uv run python -m chemq.ingest

test:            ## 跑单元测试（SQL 护栏在这里）
	cd ai && uv run pytest -q

test-snowflake:  ## Snowflake 集成测试：真连 NZ_POWER（读 .env 里的账号和私钥；平时 make test 不跑它）
	cd ai && CHEMQ_SNOWFLAKE_IT=1 CHEMQ_DOMAIN=nz_power CHEMQ_SQL_DIALECT=snowflake uv run pytest -q -m snowflake

eval-dry:        ## 不调 API，只自检评测集
	cd ai && uv run python evals/run_eval.py --week 6 --dry

eval:            ## 跑评测  用法: make eval WEEK=1  （ENGINE=agent 换做法；SET=holdout 跑新题；HOLDOUT=/路径/文件.jsonl 用仓库外的题；REPORT=runs/xx.json 指定报告文件，默认 eval-report.json）
	cd ai && $(QUERY_ENV) uv run python evals/run_eval.py --week $${WEEK:-1} --engine $${ENGINE:-pipeline} --set $${SET:-golden} $(if $(HOLDOUT),--file "$(abspath $(HOLDOUT))") --json "$(abspath $(or $(REPORT),eval-report.json))"

eval-router:     ## Router 单独评测（只调 Router，便宜）：意图对不对、跑几次稳不稳  用法: make eval-router DOMAIN=nz_power FILE=domains/nz_power/eval/router_dev.yaml REPEAT=3 REPORT=runs/router-dev-base.json
	@if [ -z "$(FILE)" ]; then echo '要指定 FILE=题目文件（router_dev.yaml 或 cases.yaml）'; exit 1; fi
	@mkdir -p runs
	cd ai && $(QUERY_ENV) uv run python evals/run_router.py --file "$(abspath $(FILE))" --repeat $${REPEAT:-1} $${ONLY:+--only $$ONLY} --json "$(abspath $(or $(REPORT),runs/router-latest.json))"

check-holdout:   ## 最终测量前自检仓库外的 holdout：格式校验 + 题目没出现在任何提示词里（不调模型）  用法: make check-holdout DOMAIN=nz_power HOLDOUT=$HOME/路径/文件.jsonl
	@if [ -z "$(HOLDOUT)" ]; then echo '要指定 HOLDOUT=/路径/文件.jsonl（用 $$HOME，不要用 ~）'; exit 1; fi
	@if [ ! -f "$(abspath $(HOLDOUT))" ]; then echo "找不到 $(abspath $(HOLDOUT))"; exit 1; fi
	cd ai && $(QUERY_ENV) uv run python evals/run_eval.py --week 6 --dry --file "$(abspath $(HOLDOUT))"
	cd ai && $(QUERY_ENV) CHEMQ_HOLDOUT_FILE="$(abspath $(HOLDOUT))" uv run pytest -q tests/test_prompt_rules.py -k external_holdout

demo-local:      ## 本机直接跑演示界面（不用 Docker）；DIALECT=snowflake 连 Snowflake（录屏用）  用法: make demo-local DOMAIN=nz_power DIALECT=snowflake
	@docker rm -f chemq-nz-demo >/dev/null 2>&1 || true
	cd ai && $(QUERY_ENV) CHEMQ_DAILY_QUESTION_LIMIT=0 sh -c 'uv run uvicorn chemq.api:app --host 127.0.0.1 --port 8000 & trap "kill $$!" EXIT; uv run streamlit run src/chemq/ui.py --server.headless true --browser.gatherUsageStats false'

docker-build:    ## 构建演示镜像（NZ 包 + DuckDB 服务库；本机原生架构，部署时 Azure 会按 amd64 重新构建）
	@test -f domains/nz_power/data/serving.duckdb || (echo "缺少服务库：先 make duckdb-serve"; exit 1)
	docker build --build-arg UV_VERSION=$$(uv --version | cut -d' ' -f2) -t chemq-nz:local .

docker-run:      ## 本机跑演示容器，打开 http://localhost:8501（.env 只读挂进去，不进镜像；LIMIT= 设每日上限，默认 50）
	@docker rm -f chemq-nz-demo >/dev/null 2>&1 || true   # 上一次没停掉的演示容器先删掉，免得端口被占
	docker run --rm --name chemq-nz-demo -p 8501:8501 -v "$(CURDIR)/.env:/app/.env:ro" -e CHEMQ_DAILY_QUESTION_LIMIT=$${LIMIT:-50} chemq-nz:local

docker-stop:     ## 停掉本机的演示容器
	docker rm -f chemq-nz-demo

# 线上演示（W4，11/30 上线）：资源组、镜像仓库、Container App 的名字。改了名字就改这里。
AZ_RG  ?= rg_chemq_demo
AZ_ACR ?= chemqnzdemo2026
AZ_APP ?= chemq-nz-demo

azure-deploy:    ## 重新发布线上演示：云端构建 amd64 镜像，标签用当前提交号（有未提交的改动会拒绝）
	@test -z "$$(git status --porcelain)" || (echo "有未提交的改动：先提交，线上版本要能对应到一个提交号"; exit 1)
	az acr build --registry $(AZ_ACR) --image chemq-nz:$$(git rev-parse --short HEAD) --platform linux/amd64 .
	az containerapp update --name $(AZ_APP) --resource-group $(AZ_RG) --image $(AZ_ACR).azurecr.io/chemq-nz:$$(git rev-parse --short HEAD)

eval-rag:        ## 检索评测：向量 / BM25 / 混合 各自的 Hit@K、Recall@K（需先 make ingest；默认 8 条，K=5 对比）
	@mkdir -p runs
	cd ai && uv run python evals/run_retrieval.py --k $${K:-8} --json ../runs/retrieval-k$${K:-8}.json

eval-kb:         ## 知识库问答评测：检索 + Claude 回答 + 引用（需 API key；用法 make eval-kb ONLY=K13,K19）
	@mkdir -p runs
	cd ai && uv run python evals/run_kb_answer.py --json ../runs/kb-latest.json $${ONLY:+--only $$ONLY}

critic-lab:      ## 破坏实验 B：往 Agent 回答里塞假数字看 Critic 抓不抓得住（REFRESH=1 重新让 Agent 答题）
	cd ai && uv run python evals/critic_lab.py $${REFRESH:+--refresh}

runs-kb:         ## 知识库问答连跑 N 次  用法: make runs-kb N=3 G=kb-top8（G 是存档名前缀）
	@mkdir -p runs
	@for i in $$(seq 1 $${N:-3}); do \
		echo "=== 第 $$i 次 ==="; \
		(cd ai && uv run python evals/run_kb_answer.py --json ../runs/$${G:-kb}-$$i.json | tail -7) || true; \
	done

agg:             ## 聚合多次评测  用法: make agg G=after   (读 runs/after-*.json)
	@cd ai && uv run python evals/aggregate.py ../runs/$${G:-after}-*.json --name "$${G:-after}"

agg-vs:          ## 对比两组  用法: make agg-vs A=base B=after
	@cd ai && uv run python evals/aggregate.py ../runs/$${A:-base}-*.json --name "$${A:-base}" \
		--vs ../runs/$${B:-after}-*.json --vs-name "$${B:-after}"

runs:            ## 连跑 N 次并存档  用法: make runs G=after N=3
	@mkdir -p runs
	@for i in $$(seq 1 $${N:-3}); do \
		$(MAKE) --no-print-directory eval WEEK=$${WEEK:-2} || true; \
		cp eval-report.json runs/$${G:-after}-$$i.json; \
	done
	@$(MAKE) --no-print-directory agg G=$${G:-after}

lint:
	cd ai && uv run ruff check src evals solutions tests

clean:           ## 清掉缓存和临时产物
	rm -rf ai/.venv ai/.pytest_cache ai/.ruff_cache eval-report*.json
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

duckdb-serve:    ## 生成 NZ 的 DuckDB 服务库（只含白名单对象，按 as_of 截断并核对快照）
	CHEMQ_DOMAIN=nz_power uv run --project ai --quiet python scripts/build_duckdb_serving.py

sync-nz-metrics: ## 把 nz-power-pipeline 的指标字典复制进 domains/nz_power/（上游有未提交改动会拒绝）
	$(PY) scripts/sync_nz_metrics.py --repo $(NZ_REPO)

check-nz-metrics: ## 核对 NZ 指标字典：没被手改、和上游一致（找不到上游只核对前者）
	$(PY) scripts/sync_nz_metrics.py --repo $(NZ_REPO) --check
