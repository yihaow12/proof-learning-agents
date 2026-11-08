# 参考项目与取舍

以下链接来自本项目方案阶段的公开资料核对。这里只借鉴职责划分与评估思路，当前代码为新实现，没有直接复制这些仓库的实现。仓库、许可证和可运行性可能继续变化，实际复用前应以对应版本为准。

| 项目 | 相近之处 | 本项目采用的取舍 |
| --- | --- | --- |
| [ES-LLMs / AIED 2026 toolkit](https://github.com/nizamkadirteach/aied2026-es-llms) | 教学状态、控制与表达分离 | 使用显式控制器；不直接继承其中所有帮助限制或模拟评估结论 |
| [QED](https://github.com/minjaedavidpark/QED) | 证明学习的分解、辅导、核验等角色 | 把角色限制为独立输入输出，另加原答与帮助的证据账本 |
| [Rivier Adaptive-Learning](https://github.com/Rivier-Computer-Science/Adaptive-Learning) | 多角色自适应学习，状态化调度 | 用四个按需角色控制复杂度 |
| [MathTutor](https://github.com/dikshant182004/MathTutor) | 数学辅导、图式编排与状态 | 本版聚焦证明与独立表现，不优先建设大型 RAG 管线 |
| [SMART RAG](https://github.com/digillab-lmu/smart-rag) | 学习记忆、课程内容和先修关系 | 小规模先修列表先行，教材检索留待下一阶段 |

相关研究和官方资料：

- [AgentHPO, CPAL 2025](https://proceedings.mlr.press/v280/liu25c.html)：借鉴配置提案、执行与反馈的实验闭环。
- [AutoML-Agent, ICML 2025](https://proceedings.mlr.press/v267/trirat25a.html)：借鉴多角色分工，不将 AutoML 的目标函数直接套到学生上。
- [Faster Teaching via POMDP Planning](https://onlinelibrary.wiley.com/doi/10.1111/cogs.12290)：教学中的隐藏状态与序贯决策视角。
- [MathTutorBench, EMNLP 2025](https://aclanthology.org/2025.emnlp-main.11/)：教学能力需要独立于单纯解题进行评价。
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses)：本版 Responses 结构化输出接口依据。
- [GitHub Pages documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site)：代码托管与运行动态后端需要分开考虑。

上述引用不是本项目有效性的证据。尤其不能从“使用多角色”“模型解题率高”或“模拟学生答对”推出真实学习者的延迟保持得到提升。
