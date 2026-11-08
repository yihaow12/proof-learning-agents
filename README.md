# 证·学 · Proof Learning Agents

一个面向**证明型数学学习**的多智能体原型：单题互动、独立证明审查、按请求提供帮助、保留首次表现，以及使用未见题进行延迟复测。

它的设计目标是帮助学习者独立重建论证。答对、得到帮助后答对、隔一周仍能答对，是三种不同的证据。

**状态：v0.1 本机单用户 MVP。** 默认是清楚标注的离线演示；可配置 OpenAI Responses API 接入真实模型。没有配置模型时，任意证明只保存为“待核实”，不会被假装批改通过。真实模型审查准确率和实际教学效果尚未测得。

## 先运行

需要 Python 3.11 或更新版本。解压后进入含 `pyproject.toml` 的目录。

Windows PowerShell：

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m proof_learning
```

macOS / Linux：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m proof_learning
```

打开 **http://127.0.0.1:8000**。勾选已经学过的范围后开始。默认整除单元包含 1 道练习与 2 道未见复测题；选更多已学主题可以使用更多题目。

离线模式可以体验完整流程：写原答 → 保存待核实 → 主动要提示或解答 → 下一次学习 → 新题复测 → 导出记录。离线模式不会自动判对，也不会产生模型通过证据。

学习记录写入当前目录的 `data/learning.db`，刷新或重启可恢复。浏览器保存当前记录入口和未提交的草稿；草稿不会自动进入服务器证据。使用“导出记录”可保存 JSON。浏览器数据被清理后，可用导出 JSON 中的 `record.id` 通过 API 找回仍存在数据库里的记录；本版没有导入功能。

## 接入真实模型

默认模式始终是 `demo`，即使环境里已有密钥也不会自动产生 API 调用。需要同时设置 `PROOF_MODE=live`、`OPENAI_API_KEY`、`OPENAI_MODEL`，然后重启服务。

Windows PowerShell（把占位值换成本机配置；不要把密钥提交到 GitHub）：

```powershell
$env:PROOF_MODE = "live"
$env:OPENAI_API_KEY = "YOUR_API_KEY"
$env:OPENAI_MODEL = "YOUR_STRUCTURED_OUTPUT_CAPABLE_MODEL"
.venv\Scripts\python.exe -m proof_learning
```

macOS / Linux：

```bash
export PROOF_MODE=live
export OPENAI_API_KEY="YOUR_API_KEY"
export OPENAI_MODEL="YOUR_STRUCTURED_OUTPUT_CAPABLE_MODEL"
.venv/bin/python -m proof_learning
```

选择你账户可用、支持 Responses API 严格 JSON Schema 输出的模型。本项目没有绑定某个 ChatGPT 套餐或模型名称；API 使用单独计费。`.env.example` 只是配置模板，程序**不会自动读取 `.env`**。

实时模式下，当前角色需要的题目、证明或学习证据会发送到模型服务；本地数据库不会被整体上传。代码使用 `store: false`，这不是对供应商全部数据留存政策的保证。每次模型调用的模型名与输入/输出 token 数会记录在调度轨迹中，不伪造美元费用。

| 配置 | 默认值 | 含义 |
| --- | --- | --- |
| `PROOF_MODE` | `demo` | `demo` 或 `live` |
| `PROOF_DB` | `data/learning.db` | 本机 SQLite 文件 |
| `PROOF_REVIEW_DAYS` | `7` | 延迟复测间隔，至少 1 天 |
| `PROOF_PORT` | `8000` | 本机监听端口 |
| `OPENAI_MODEL` | 无 | 由使用者明确选择 |

## 四个角色如何协作

| 角色 | 本版实际行为 | 什么时候调用模型 |
| --- | --- | --- |
| 主导师 | 唯一互动界面；展示题目、按请求解释概念、呈现审查结论 | 用户请求概念解释时；审查结论由固定模板呈现，避免再改写数学判断 |
| 教研员 | 从已经核对的题库中选择范围内的一道新练习 | 开始记录或换题时 |
| 证明审查员 | 只看题目、原证明与约定，检查缺口，接受题目允许的不同路线 | 提交或重新审查原答时 |
| 复习测评员 | 从未见题中选择复测活动 | 开始到期复测时；日期安排由规则执行 |

它们是独立输入输出契约和上下文的角色，可以共用一个基础模型。本版按需顺序调用，不要求四个常驻进程同时聊天。**教学控制器是程序，不是第五个大模型**：它限制可用题目、决定模式切换、校验模型输出，并统一提交状态。

更详细的比较、架构和设计取舍见 [设计介绍](docs/DESIGN.md)。

## 已实现的规则

- 每次只有一个活动题；练习、无提示复测和待核实状态明确区分。
- H1/H2/H3 提示仅在请求后展示。可以在尚未作答时直接要完整解答；不强迫先做题。
- 概念说明也按帮助记录。复测中要帮助会转入辅导，之后不再记为本题首次独立通过。
- 首次原答、首次审查、后续修补和重新审查各自保留；模型改判不会删除以前的判断。
- 成功证据分为定义、工具选择、证明构造、迁移和延迟保持，不输出未经校准的掌握概率。
- 下一次学习复测与延迟复测使用未见题；反复点击“下一次学习”不能让日期提前到期。
- 同一个本机数据库中，换记录后再次见到相同题目会按重复题处理。该检测不能知道你在别处看过哪些题。
- 请求编号实现幂等重试；版本号和 SQLite 事务防止两个窗口互相覆盖记录。模型调用在事务外完成：冲突时最多可能重复付一次推理费用，但只提交一个状态版本。
- 未请求的参考答案、分级提示不进入初始 API 响应、页面源码或导出记录。已请求过的解答会留在记录中。

当前题库是 **12 道项目自编补充题**，包含整除、gcd、Bézout、Euclid 引理。每个主题 1 道普通练习、2 道复测题；这是有限的流程试点，不是一门完整课程，也没有导入任何人的已有学习进度。原始题目、提示和解答见服务器端 `curriculum.py`。开源本机应用无法阻止使用者主动打开源代码看答案。

## 验证

```bash
python -m unittest discover -v
```

后端测试不需要密钥，覆盖证据隔离、无答案泄露、失败回退、范围约束、跨记录重复题、并发冲突、幂等请求、持久化、复测日期和 API 输出结构。有限整数枚举用于查找题库命题的小反例，**不等同于形式化证明**。

本次实现已完成的验证与未完成项详见 [验证记录](docs/VALIDATION.md)。仓库也提供可选浏览器端到端脚本 `scripts/browser_smoke.py`，以及 16 个用于真实审查的人工编写案例。

接入密钥后可显式运行审查评估（会产生 API 费用；不会更改学习数据库）：

```bash
python scripts/evaluate_reviewer.py --live
```

结果写入 `data/reviewer-evaluation.json`，分别报告匹配数、错误通过数和无法判断数。小型人工案例不是独立学术 benchmark，也不提供“多智能体提高了多少学习效果”的结论。

## 挂到 GitHub

这是可以上传 GitHub 的完整源码项目，含 MIT 许可证、运行说明和 GitHub Actions 测试工作流。默认不会提交密钥、数据库、草稿或评估输出。

如果你拿到的是 ZIP，先在解压目录初始化仓库；如果目录已经有 `.git`，跳过初始化步骤。下面选择**私有仓库**作为默认起点：

```bash
git init -b main
git add .
git commit -m "Add proof learning agents MVP"
gh auth login
gh repo create proof-learning-agents --private --source=. --remote=origin --push
```

`git commit` 使用你本机 Git 已配置的身份。也可以在 GitHub 网页创建仓库，再按页面提供的 remote 命令推送。

GitHub 保存源码；运行 FastAPI、SQLite 和模型调用还需要本机或另外的服务器。GitHub Pages 不运行这个 Python 后端。本版默认只绑定 `127.0.0.1`，没有多用户认证，不能把它直接当作公网多人产品部署。

## 目录

```text
src/proof_learning/
  controller.py       教学状态转换与证据规则
  agents.py           四个角色及各自契约
  provider.py         Responses API 与严格输出校验
  store.py            SQLite、版本和命令事件
  curriculum.py       12 道题、参考解答和范围依赖
  app.py              FastAPI 接口与本机访问约束
  static/             浏览器界面
tests/                无密钥自动化测试
evals/                真实审查用人工案例
scripts/              浏览器检查与审查评估
docs/                 设计、接口、验证和参考项目
```

## 下一步边界

尚未实现：手写识别、教材检索、自动生成且核验新题、形式化证明检查、完整模拟考试、BKT/POMDP 策略学习、学习记录导入、多人部署和真实学习效果实验。最值得先做的是用真实模型跑审查案例，再进行几次实际学习；得到误判和复测证据后再扩展架构。
