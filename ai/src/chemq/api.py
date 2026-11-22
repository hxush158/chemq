"""FastAPI 服务（阶段二 W4 部署到 Azure Container Apps，见 docs/10-flagship-plan.md）。

和上游网关的分工（原来的 .NET 网关已经移除，C# 另外单独学）：
    上游网关    认证、数据权限(user -> scope)、审计、限流、幂等
    本服务      AI 编排与取数，只信任网关传来的 X-Chemq-Scope / X-Chemq-User

为什么不让 Python 服务直接做认证：企业里认证/授权/审计通常已经有统一的一层，
AI 服务应该是可替换的组件，而不是另起一套权限体系。这个回答在架构面试里很加分。

W4 公网演示没有网关，所以这里多了一道"每日提问上限"（11/22 Hui 选的防滥用方案 A）：
每次 /ask 都会花真实的 API 费用，链接公开后任何人都能调用。上限放在 API 而不是界面里，
直接调 API 也绕不过去。计数在内存里，是软上限；硬上限是 Anthropic 后台的月度花费上限。
"""
from __future__ import annotations

import threading
from datetime import date, datetime, timezone

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from .config import settings
from .pipeline import answer
from .schemas import Answer

app = FastAPI(title="ChemQ AI Service", version="0.1.0")


class AskRequest(BaseModel):
    question: str
    as_of: str | None = None          # 不传就用领域包的 eval.as_of


class DailyLimit:
    """按 UTC 日期计数；limit=0 表示不限。同步接口跑在线程池里，所以要加锁。"""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._day: date | None = None
        self._count = 0
        self._lock = threading.Lock()

    def take(self, today: date | None = None) -> bool:
        today = today or datetime.now(timezone.utc).date()
        with self._lock:
            if today != self._day:
                self._day, self._count = today, 0
            if self.limit and self._count >= self.limit:
                return False
            self._count += 1      # 失败的请求也算：模型调用的钱已经花了
            return True


limit = DailyLimit(settings().daily_question_limit)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.post("/ask", response_model=Answer)
def ask(
    req: AskRequest,
    x_chemq_scope: str | None = Header(default=None),
    x_chemq_user: str | None = Header(default=None),
) -> Answer:
    if not x_chemq_user:
        raise HTTPException(401, "缺少 X-Chemq-User；请求必须经过网关")
    if not limit.take():
        raise HTTPException(
            429, "The demo's daily question limit has been reached. Please try again tomorrow (UTC)."
        )
    return answer(req.question, as_of=req.as_of, scope=x_chemq_scope)
