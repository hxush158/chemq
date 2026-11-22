# NZ 电力演示（阶段二 W4）：FastAPI + Streamlit 一个容器，DuckDB 服务库打进镜像，不依赖 Snowflake。
# 构建：make docker-build（会把本机 uv 的版本传进来，和生成 uv.lock 的版本一致）。
# 默认值给在 Azure 上构建时用（az containerapp up --source 不传构建参数）；本机升级 uv 后同步改这里。
ARG UV_VERSION=0.12.18
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:3.12-slim
COPY --from=uv /uv /uvx /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# 先只装依赖：代码改了不用重装依赖，构建快
COPY ai/pyproject.toml ai/uv.lock ai/
RUN cd ai && uv sync --frozen --no-dev --extra db --extra serve --extra ui --no-install-project

# 代码和领域包。config.py 按源码位置找仓库根目录（parents[3]），所以保持仓库里的目录结构，
# 项目以可编辑方式装进虚拟环境，代码留在 /app/ai/src。
COPY ai/src ai/src
COPY domains/nz_power domains/nz_power
COPY scripts/start.sh scripts/start.sh
RUN cd ai && uv sync --frozen --no-dev --extra db --extra serve --extra ui

ENV PATH=/app/ai/.venv/bin:$PATH \
    CHEMQ_DOMAIN=nz_power \
    CHEMQ_SQL_DIALECT=duckdb \
    CHEMQ_DUCKDB_PATH=/app/domains/nz_power/data/serving.duckdb

# 不用 root 运行
RUN useradd --create-home app && chown -R app /app
USER app

EXPOSE 8501
CMD ["sh", "/app/scripts/start.sh"]
