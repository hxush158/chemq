"""集中配置。W0 完成，之后每周只往这里加，不散落在各处。

【踩过的坑】env_file 必须用绝对路径。
写 ".env" 是相对当前工作目录 —— `cd ai && uv run chemq` 会去找 ai/.env，
而 .env 在仓库根目录，于是配置全是默认值、api_key 是空串，
SDK 报一个和"没配 key"毫无关系的 TypeError。
配置文件的查找路径要锚在代码位置上，不要锚在"你从哪个目录敲的命令"上。
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> chemq -> src -> ai -> 仓库根
ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # 元组：后面的覆盖前面的。根目录的 .env 是主配置，
        # ai/.env 存在时可以就近覆盖（平时不需要建）。
        env_file=(ROOT / ".env", ROOT / "ai" / ".env"),
        env_file_encoding="utf-8",
        env_prefix="CHEMQ_",
        extra="ignore",
    )

    # --- Claude ---
    anthropic_api_key: str = ""
    # 留空则走官方 https://api.anthropic.com。
    # 只有在你确实要走第三方网关/自建代理时才设 CHEMQ_ANTHROPIC_BASE_URL。
    # 注意：SDK 还会读裸的 ANTHROPIC_BASE_URL 环境变量 —— 那个是最常见的"我明明没配却连不上"的元凶。
    anthropic_base_url: str = ""
    model_router: str = "claude-haiku-4-5-20251001"   # 便宜快：意图路由/改写
    model_sql: str = "claude-sonnet-5"                # 主力：Text-to-SQL / 叙述
    model_critic: str = "claude-sonnet-5"             # 复核
    max_output_tokens: int = 2048
    # output_config.effort: low / medium / high(默认) / xhigh / max
    # 控制这次响应总共花多少 output token（含思考）。留空 = 不传，用 API 默认值。
    # 注意：Haiku 4.5 不支持 effort；只有 Sonnet 4.6+ / Opus 4.5+ / Fable / Mythos 支持。
    effort: str = ""

    # --- 领域包 ---
    # domains/<domain>/ 下的业务内容（指标字典、术语表、评测集……）。见 chemq/domain.py
    domain: str = "chem"

    # --- 数据库 ---
    # 目标引擎。换引擎只改这一个值 —— 业务代码里不该出现 if dialect == ...
    # postgres：W1-W4 的学习环境（Docker 一键重建，评测跑得快，RAG 用 pgvector）
    # doris   ：W5 接入，客户侧的真实引擎（MySQL 协议，OLAP MPP）
    # duckdb  ：阶段二 W1，NZ 包的引擎
    # snowflake：阶段二 W2，NZ 包的第二个引擎（数据由 nz-power-pipeline 放进 NZ_POWER.MART）
    sql_dialect: Literal["postgres", "doris", "duckdb", "snowflake"] = "postgres"

    pg_dsn: str = "postgresql://chemq_app:chemq@localhost:5432/chemq"
    pg_dsn_readonly: str = "postgresql://chemq_ro_login:chemq@localhost:5432/chemq"

    # Doris 走 MySQL 协议，FE 查询端口默认 9030（不是 8030，那是 HTTP/Stream Load 口）。
    # 只读账号的行级权限不是会话变量，而是绑在 role 上的静态谓词，
    # 所以 W5 这里很可能要变成「一个大区一个 DSN」，见 docs/weekly/w5.md
    doris_dsn: str = ""
    doris_dsn_readonly: str = ""

    # --- DuckDB ---
    duckdb_path: str = ""      # 服务库（make duckdb-serve 生成），引擎只读连它
    duckdb_source: str = ""    # dbt 产出的 DuckDB 文件路径（make duckdb-serve 的源）

    # --- Snowflake（W2）--- 设计见 docs/10-flagship-plan.md 的 W2 一节
    # 只读：角色 NZ_REPORTER 只能读 NZ_POWER.MART。用户是 TYPE=SERVICE，只能密钥对登录（没有密码这一项）。
    # 私钥文件在仓库外、加密；密码短语放 .env（.claude/settings.json 禁止读 .env 和 ~/.snowflake/）。
    snowflake_account: str = ""            # 账号标识 <组织名>-<账号名>
    snowflake_user: str = ""               # 查询用的 SERVICE 用户
    snowflake_private_key_path: str = "~/.snowflake/chemq_reporter.p8"
    snowflake_private_key_password: str = ""
    snowflake_role: str = "NZ_REPORTER"
    snowflake_warehouse: str = "WH_XS"
    snowflake_database: str = "NZ_POWER"

    statement_timeout_ms: int = 8000
    max_rows: int = 500

    # 公网演示的每日提问上限（/ask 计数，按 UTC 日期清零）。0 = 不限，只在本机开发时用。
    # 计数在内存里：容器重启或缩到 0 再起来会清零，所以是软上限；硬上限是 Anthropic 后台的月度花费上限。
    daily_question_limit: int = 200

    # --- 护栏 ---
    # 白名单（能查哪些视图 / 维度表）在领域包里：domain().allowed_relations

    # --- AWS ---
    aws_region: str = "ap-southeast-2"        # Sydney：离 Auckland 最近
    # aws login --profile chemq 建的那个 profile。凭证是临时的（每 15 分钟自动轮换），
    # 不存长期 access key —— 所以这里只放 profile 名，没有 key。
    aws_profile: str = "chemq"

    # --- RAG（W3）--- 设计说明见 docs/03-rag.md
    embed_model: str = "amazon.titan-embed-text-v2:0"
    embed_dim: int = 1024                  # 必须和 kb_chunk.embedding 的 vector(1024) 一致
    rag_rrf_k: int = 60                    # RRF 的 k：名次的钝化程度
    rag_candidates: int = 20               # 每一路先各取多少条，再融合
    # 交给 Claude 的检索条数。W3 对比（34 块 / 13 题，各跑 3 次）：
    #   5 条：Recall 0.87，引用正确率 0.92，K04 误拒（两条依据只拿到一条）
    #   8 条：Recall 1.00，引用正确率 1.00，误拒 0；擦边题仍 4/4 拒答；成本 +21%
    rag_top_k: int = 8
    # 向量这一路的最低余弦相似度。低于它、且没有标识符/术语字面命中 → 判"无命中"。
    # W3 第 5 步标定（Titan V2，34 块）：有答案题最低 0.408（K13 靠术语信号，不算），
    # 无答案题最高 0.192，取两者中间。换 embedding 模型或知识库大变后要重新跑 make eval-rag 标定。
    rag_min_cosine: float = 0.30
    s3_kb_bucket: str = ""
    ddb_session_table: str = "chemq-sessions"

    @property
    def env_file_path(self) -> Path:
        """给诊断用：告诉你它到底在读哪个文件。"""
        return ROOT / ".env"

    @property
    def dsn(self) -> str:
        """当前方言的可写连接串。"""
        return self.doris_dsn if self.sql_dialect == "doris" else self.pg_dsn

    @property
    def dsn_readonly(self) -> str:
        """当前方言的只读连接串 —— 模型取数用的就是这个。"""
        return self.doris_dsn_readonly if self.sql_dialect == "doris" else self.pg_dsn_readonly


@lru_cache
def settings() -> Settings:
    return Settings()
