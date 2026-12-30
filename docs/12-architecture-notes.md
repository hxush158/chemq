# 架构讲稿（Hui 的讲法）

每步开始 Claude 给架构简报，Hui 用自己的话讲回来 3–5 句，Claude 只纠正事实错误。
W4 把这里改成 README 的设计说明和面试稿。

## W3 第 1 步 · 评测数据链路：标准答案从哪来、凭什么可信（11/14）

**Hui 的讲法**

> 标准答案随着时间变化和源数据变化不是一个固定值，而是根据一个计算方法得到，所以用 SQL 算；
> cases 里有和常见场景相关的问题意图和 method，通过 nz-power 审口径是为了保证问的数和 nz-power 的口径一致。
> holdout 独立计算是为了避免数据处理过程中产生错误。

**纠正**

1. 时间本身不会让答案变：题目写的是具体日期，基准日固定为 2026-09-30。会变的是数据（上游重算或修正，
   比如 W2 的 avg_price 43 行、字典升到 11.2）。用 SQL 还有一个更重要的原因：口径写成 SQL 才能被审查、
   被复现，也才能拿到 Snowflake 上复核；手填的数字没人能审。
2. cases 在 chemq 仓库（`domains/nz_power/eval/cases.yaml`），nz-power 只负责审。审口径防的是一种评测自己发现不了的错：
   参考 SQL 和系统按同一种理解算，理解错了两边照样一致，评测照样打勾。
3. holdout 那句是对的。更准确地说：holdout 的答案由 nz-power 从原始文件独立算，不经过 MART，也不经过我们的参考 SQL，
   所以服务库或 MART 本身有错、参考 SQL 写错，都能被它发现。

**修订版**

> 标准答案不是手填的数字，而是 SQL 算出来的：数据被上游修正时重算一次就行，口径写成 SQL 也才能审、能在 Snowflake 上复核。
> 但参考 SQL 和系统可能犯同一个理解错误，这时评测照样通过，所以要加两道外部检查：
> nz-power 审每道题的口径（method），保证"问的数该不该这么算"；
> holdout 的答案由 nz-power 从原始文件独立计算，不经过我们的服务库和 SQL，用来发现数据处理链路本身的错误。

## W3 第 2 步 · 调规则修在哪一层（11/15）

**Hui 的讲法**

> 调规则时要修在最通用的那一层，是要分析处理规则的执行逻辑；给每道错题加专门的示例，是没办法穷尽可能出现的错误。

**补充**（没有事实错误，补两点）

1. "最通用的那一层"就是错误根源所在的那一层：口径没写清楚就改字典，规则缺了就改规则，代码走错就改代码。修一次，同一类题都受益，包括没见过的 holdout 和真实用户的问题。
2. 给错题加专门示例还有一个更隐蔽的害处：golden 分数会虚高。示例等于把答案透露给了模型，golden 测的就变成了"见没见过"，而不是"会不会"，最后在 holdout 上露馅。这和 W2 few-shot 泄题是同一个机制。

**修订版**

> 失败要找到根源所在的那一层去修：字典、规则还是代码。修一次，同类问题都对，包括没见过的题。
> 给每道错题加专门示例，一是穷尽不了，二是等于把答案透露给模型，golden 分数虚高，holdout 上才露馅。

## W3 第 3 步前 · holdout 的隔离靠机制（11/17）

**Hui 的讲法**

> 新的泄题检查只报行号、不打印题目，是为了防止向权限不够的用户展示题目的详细内容。

**纠正**

方向对，但要防的不是"权限不够的用户"，而是**调规则的那一方**，主要就是 Claude。holdout 有效的前提是调规则的人没见过它；
测试失败时的输出会被贴进对话、留在终端历史里，将来接上 CI 还会出现在公开的运行日志里，这些都是泄漏的渠道。
只报行号，Hui 自己能按行号找到题目，别人拿到输出也看不到内容。

**修订版**

> holdout 的价值在于调规则的一方从没见过它。测试输出会被贴进对话、写进日志，所以检查失败时只报行号、不打印题目：
> 文件的主人能按行号定位，输出流到哪里都不泄题。同样的道理，题目放在仓库外、git 忽略那个路径——隔离靠机制，不靠记性。

## 方向 A 第 2 步 · 意图由代码组合，不让模型直接选（12/11）

**Hui 的讲法**

> 意图由代码组合而不是让模型直接选择，主要是为了将语义理解（Semantic Understanding）与路由决策（Routing Decision）解耦。LLM 负责识别用户是否存在指标查询、知识查询等基础需求，代码则根据明确的业务规则组合出最终意图，例如 mixed。这种设计能够降低模型的判断复杂度，提高路由决策的确定性、可解释性、可测试性和可扩展性，但实际识别准确率仍需通过 Evaluation 验证。其背后体现了 AI Engineering 的一个核心设计原则：让模型处理不确定性的语义理解，让代码处理确定性的业务逻辑（LLM for reasoning, code for deterministic decisions）。
**纠正**

方向对："模型管语义、代码管规则"就是这次的设计。三处要补准：

1. **缺了"为什么原来会错"。** 一次 5 选 1 时，问题同时要数字和解释，模型得自己注意到第二个需求；
   主问题很显眼，后面一句很短的追问就被盖过去了（N038 "…, and is that a market price?"，3 次对 1 次）。
   拆成两个互相独立的是/否，等于逼模型对每个需求单独看一遍。再加上"先摘原话、再下结论"（字段顺序就是生成顺序），
   判错时能看出卡在哪一步。这才是准确率提高的来源。
2. **"确定性"只说对了一半。** 两个是/否仍然是模型判断的，并不确定；确定的是组合那一步。准确率提高来自"问模型的问题变简单了"，
   不是来自代码。所以后半句"仍需评测验证"很重要，最好直接带上数字：Router 单独 golden 38/40 → 40/40，holdout 0.65 → 0.95；
   剩下的唯一错题 H213 还是同一类（中文的短追问），说明问题小了、没有消失。
3. **"可扩展性"要说具体。** 例如"两个都否算什么"（定为 knowledge_lookup）、去掉 chitchat，都是改几行代码加一个单元测试，
   不用重写提示词、也不用重跑一遍提示词调试。

**修订版**

> 以前让模型一次从 5 个意图里选一个，"数字加一句短追问"的题常被选成纯取数：主问题太显眼，追问被盖过去了。
> 现在模型只回答两个独立的是/否——要不要查数据、要不要解释——每个先摘问题原话做证据，再由代码按固定规则组合成意图。
> 模型的问题变简单了，判错时也看得出卡在哪一步；组合规则是确定的，改规则就是改几行代码加一个单元测试。
> 效果靠评测说话：holdout 路由准确率 0.65 → 0.95，剩下的一道错题还是同一类，所以是变好了，不是解决了。

**English version (for interviews)**

> At first, the router asked the model to pick one of five intents in a single step. Questions that asked for a number and then added a short follow-up, like "…and is that a market price?", were often routed as numbers only: the main question was so prominent that the follow-up got lost.
> So I changed what the model has to decide. It now answers two independent yes/no questions — does this need data, and does it need an explanation — and before each answer it quotes the words in the question that support it. Code then combines the two answers into the intent with fixed rules.
> Each question the model answers is simpler, and when it gets one wrong, the quoted evidence shows exactly which judgement failed. The combination rules are deterministic, so changing one is a few lines of code and a unit test, not another round of prompt tuning.
> The evaluation is what tells me it worked: on a fresh holdout set, routing accuracy went from 0.65 to 0.95. The one remaining miss is the same kind of question, so the problem got much smaller, but it isn't gone.
