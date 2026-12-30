# ChemQ · 经营分析智能问数

该项目是对我此前为一家中国化工制造企业交付的 AI 数据分析服务进行脱敏后重新构建的版本，所有数据、名称和客户信息均为虚构。

**以学习复习为目的**的 AI 应用开发训练项目，练习场景是流程工业（化工）的经营分析问数。

## NZ 电力领域评测（阶段二）

**在线演示：** [chemq-nz-demo（Azure Container Apps）](https://chemq-nz-demo.delightfulbush-afe1c1f4.australiaeast.azurecontainerapps.io/)，可以用英文提问新西兰批发电价和发电量。长时间没人访问后，第一次打开要等 10–30 秒；每天有提问上限。

同一套引擎跑第二个领域包：新西兰批发电价和发电数据（EMI，2026-04-01 至 2026-09-30），本地用 DuckDB，云端用 Snowflake。

| 运行 | 意图 | 执行 | 拒答 | 引用 |
|---|---|---|---|---|
| golden 40 题 · 固定流程 · DuckDB，3 次平均 | 0.98 | 1.00 | 1.00 | 0.93 |
| golden · 固定流程 · Snowflake | 1.00 | 1.00 | 1.00 | 1.00 |
| golden · Agent · DuckDB | 0.70 | 0.83 | 1.00 | 0.00（设计上无法引用） |
| **holdout 1 · 20 题 · 固定流程 · DuckDB（2026-11-17，只测一次）** | **0.65** | **0.79（11/14）** | **1.00** | **0.22** |
| **holdout 2 · 19 题 · 固定流程 · DuckDB（2026-12-22，修复后用新题只测一次）** | **0.95** | **1.00（15/15）** | **1.00** | **0.90** |
| **holdout 3 · 19 题 · 固定流程 · DuckDB（2026-12-31，再修后用新题只测一次）** | **0.95** | **1.00（15/15）** | **1.00** | **0.80** |

holdout 1 首次判分为 5/14，因答案文件格式错误重新判分一次（数值未改、未重新调用模型），两个分数都公开。
golden 是调规则用的题，接近满分在预期之内；holdout 才是真实水平。holdout 1 之后按根因修了路由（模型给两个带原文证据的是/否判断，意图由代码组合）和指标字典（按读者拆字段），再用一套新题 holdout 2 测一次；唯一答错的仍是"数字加一句很短的追问"这一类。之后用开发题复现并修了两处（提问语言不再影响路由；问一个值的状态也算要解释），holdout 3 结果和 holdout 2 持平：数字全对，解释这一侧约 19 题错 1 题，两道错题用同类开发题都没能复现。题集设计、标准答案的四道检查、重新判分的细节和差距分析见英文版 [Evaluation](README.md#evaluation--nz-electricity-domain)。

数据来源：www.emi.ea.govt.nz provided by the Electricity Authority (New Zealand)，CC BY 4.0 许可。

> 业务命名目前是占位符，见 `domains/chem/data/seed.yaml`。换成实际命名后 `make seed` 即可。

## 30 分钟跑起来

前置依赖只有 **Docker Desktop** 和 **uv**。本机不需要装 PostgreSQL 客户端，也不需要动系统 Python。
逐步说明（含 VS Code 配置）见 **[`docs/02-setup-macos-vscode.md`](docs/02-setup-macos-vscode.md)**。

```bash
cp .env.example .env          # 填 CHEMQ_ANTHROPIC_API_KEY
make up                       # 起库；首次会自动建表 + 灌 12 个月数据
make doctor                   # 环境体检 —— 出问题先跑这个
make install                  # Python 依赖装到 ai/.venv
make test                     # SQL 护栏单元测试（应该全绿）
make eval-dry                 # 评测集自检（应该 20/20）
make eval WEEK=1              # 真实评测 —— 现在会失败，因为 pipeline 还没实现
```

最后一条失败是**预期的**。让它变绿就是 W1 的任务。

> `make seed` 首次不用跑 —— 数据已经在了。它是给"改了 `domains/chem/data/seed.yaml`"
> 或"想恢复干净状态"用的。

## 目录

```
domains/chem/       领域包：指标口径字典、术语表、语义层目录、评测集、知识库文档
domains/chem/data/  schema · 语义层视图 · 只读角色与 RLS · 数据生成器 · seed.yaml（业务命名的唯一入口）
ai/src/chemq/       AI 服务层（领域无关的引擎；domain.py 选领域包）
ai/solutions/       参考实现 —— 先自己写 30 分钟再翻
ai/evals/           跑分器 ← 这是学习闭环的核心
infra/              AWS 预算告警配置（原 AWS 部署计划留下的，去留待定）
docs/concepts/      概念卡（面试复习册）
docs/labs/          破坏实验
docs/journal/       学习笔记
.vscode/            VS Code 任务、调试配置、SQLTools 连接
```

## 学习纪律

1. **先自己写 30 分钟，再问 Claude。** 卡住的那 30 分钟才是学习发生的地方。
2. **每周先跑评测再改代码。** 不知道现在多少分，就不知道改动有没有用。
3. **破坏实验不能跳。** 看它怎么坏，比看它怎么对，信息量大得多。
4. **每周写一篇笔记。** 模板在 `docs/journal/TEMPLATE.md`，三个问题，20 分钟。

Claude Code 的具体使用边界写在 `CLAUDE.md` 里，它会遵守。

## 6 周路线

| 周 | 能力目标 | 达标线 |
|---|---|---|
| W1 | 看懂一次 API 调用的全部成本构成 | `intent_acc ≥ 0.90`，缓存命中可证 |
| W2 | 明白企业 Text-to-SQL 输在口径而非语法 | `exec_acc ≥ 0.80`，`refuse_acc = 1.00` |
| W3 | 能说清 RAG 每一环坏掉时的表现差异 | `citation_acc ≥ 0.90` |
| W4 | 讲清 Client SDK / Agent SDK / CLI 的边界 | 复杂问答端到端 + Critic 能抓错 |
| W5 | 把 AI 服务放上公网且账单可控 | 线上可访问，Budget 告警生效 |
| W6 | 用数据说明系统好在哪、何时不可信 | 60 题全量评测 + CI 回归 |

完整计划见 `docs/00-learning-plan.md`。
