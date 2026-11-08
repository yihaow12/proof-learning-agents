# v0.1 验证记录

验证日期：2026-11-08。以下区分软件流程验证、模型审查验证和学习效果验证。

## 已完成

| 检查 | 结果 | 能说明什么 |
| --- | --- | --- |
| `python -m unittest discover -v` | 43 / 43 通过 | 状态、证据、接口和异常流程符合所列预期 |
| `node --check src/proof_learning/static/app.js` | 通过 | 前端 JavaScript 语法有效 |
| `scripts/dom_smoke.cjs` | 通过 | 真实前端 JS 在 jsdom 中连到临时 FastAPI，交互和 API 集成通过 |
| 启动真实 Uvicorn 子进程，HTTP 请求 `/` 和 `/api/config` | HTTP 200 | 本机服务能启动，页面与配置能被实际 HTTP 访问 |
| `pip install -e . --no-deps --no-build-isolation` | 通过 | 可编辑包可构建并安装 |
| `pip wheel . --no-deps --no-build-isolation` | 通过 | 标准 Python wheel 可构建，包含界面资源和许可证 |
| 审查评估入口未传 `--live` | 按预期拒绝运行 | 不会无意调用模型或伪造评估分数 |

43 项测试包含：

- 初始状态与导出不下发隐藏提示或答案；主动要完整解答无需先作答。
- 离线演示、模型超时、拒答、输出不完整、无效 JSON 均不产生虚假通过证据。
- 原答与首次审查不被修补覆盖；重新审查可以补充或撤回通过。
- 复核通过后正确退出待核实模式。
- 提示、概念解释、完整解答、首次反馈以及重复题对独立资格的影响。
- 前置范围、候选题 ID、未见题和复测日期约束。
- 重启恢复、任务恢复、请求幂等、版本冲突和两个并发写入只有一个成功。
- 客户端不能伪造分数或独立资格；本机跨站写入与未许可 Host 被拒绝。
- 题库命题的有限整数反例搜索，覆盖零与负数。

DOM 集成测试执行了实际的 `app.js`，并使用真实临时服务和临时数据库：勾选先修范围、创建记录、保存草稿后重载、提交含 HTML 的原答且按文本显示、要提示、看答案、换题、开启会话、切换到复测、响应丢失后的幂等重试、恢复旧题、导出记录。该测试未使用模拟的通过分数。

## 尚未完成

| 项目 | 原因 / 边界 |
| --- | --- |
| 真实 Chromium 浏览器端到端与视觉检查 | 当前执行环境不允许浏览器所需的 Unix socket；浏览器启动失败。jsdom 不验证像素布局、移动端溢出或真实下载交互。已提供浏览器脚本供适用环境运行。 |
| 真实模型 API 全链路 | 当前没有配置 API 密钥与模型。接口只用 httpx MockTransport 验证了协议与错误处理。 |
| 真实审查准确率 | 16 个人工案例已准备，尚未调用真实模型。不能把测试用的 FakeProvider 当作数学能力。 |
| 学习效果 | 没有实际学生对照试验，也没有真实延迟复测结果。 |
| GitHub Actions 云端结果 | 工作流文件已写好；没有连接并推送 GitHub，因此尚未运行。 |
| Windows 与 Python 3.11 实机 | 提供相应启动方式，当前实际执行环境是 Linux / Python 3.12。 |

本次运行环境的主要版本：Python 3.12、FastAPI 0.141.1、Pydantic 2.13.4、httpx 0.28.1、Uvicorn 0.52.1。当前 Starlette 的 TestClient 对 httpx 兼容入口产生弃用提示，但全部测试通过。

## 复现 DOM 检查

这是开发检查，不是应用运行依赖。已安装本项目后，单独准备 jsdom：

```bash
npm install --prefix /tmp/proof-learning-dom-check --no-audit --no-fund jsdom
NODE_PATH=/tmp/proof-learning-dom-check/node_modules node scripts/dom_smoke.cjs
```

脚本自行启动并关闭临时 demo 服务，删除自己的临时数据库。可通过 `PROOF_PYTHON` 指定 Python 可执行文件。它不会接入真实模型。

## 复现浏览器检查

在具有可运行 Chromium 的开发环境中准备 Playwright：

```bash
python -m pip install playwright
python -m playwright install chromium
```

开一个终端运行全新临时数据库的 demo 服务，例如 macOS / Linux：

```bash
PROOF_MODE=demo PROOF_DB=/tmp/proof-learning-browser-fresh.db PROOF_PORT=8765 python -m proof_learning
```

另一个终端运行：

```bash
python scripts/browser_smoke.py http://127.0.0.1:8765 /tmp/proof-learning-qa
```

使用从未存在过的临时数据库路径。脚本会创建测试学习记录，不要指向真实个人学习库。它检查桌面、窄屏宽度、草稿与记录恢复、帮助与复测、HTML 文本转义、重复请求、恢复旧题和导出；截图只是 QA 产物。

## 怎样检验教学设计本身

先跑 16 个真实审查案例，重点逐条复查错误通过、正确路线被拒绝、遗漏条件和反馈泄题。所有模型参数和运行结果保存下来，不能只挑表现最好的一次。

再开展少量真实学习会话，记录首次无提示表现、帮助、用时和延迟新题表现。若比较单导师与多角色，应尽量控制题库、学生状态、教学规则与推理预算；个人试点仍存在顺序和迁移干扰，不能直接宣称普遍学习增益。
