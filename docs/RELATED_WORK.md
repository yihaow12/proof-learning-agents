# Related work and tradeoffs

These links were collected during the project's earlier design review. This update translates that reference list; it does not claim a fresh source, license, or execution audit. The implementation uses the role boundaries and evaluation ideas as background and does not directly copy these repositories' code. Check the relevant versions before any future reuse.

| Project | Related ideas | Choice in this project |
| --- | --- | --- |
| [ES-LLMs / AIED 2026 toolkit](https://github.com/nizamkadirteach/aied2026-es-llms) | Separation of instructional state, control, and expression | Use an explicit controller without automatically adopting all help restrictions or simulated evaluation conclusions |
| [QED](https://github.com/minjaedavidpark/QED) | Decomposition, tutoring, and verification roles for proof learning | Bound roles through separate inputs and outputs, with an additional ledger for answers and help |
| [Rivier Adaptive-Learning](https://github.com/Rivier-Computer-Science/Adaptive-Learning) | Multiple adaptive-learning roles and stateful scheduling | Limit complexity to four roles called on demand |
| [MathTutor](https://github.com/dikshant182004/MathTutor) | Mathematics tutoring, graph orchestration, and state | Focus first on proofs and independent performance rather than a large RAG pipeline |
| [SMART RAG](https://github.com/digillab-lmu/smart-rag) | Learning memory, course content, and prerequisites | Begin with a small prerequisite list; defer textbook retrieval |

Research and official documentation retained from that review:

- [AgentHPO, CPAL 2025](https://proceedings.mlr.press/v280/liu25c.html): a configuration proposal, execution, and feedback cycle.
- [AutoML-Agent, ICML 2025](https://proceedings.mlr.press/v267/trirat25a.html): multiple roles, without directly applying an AutoML objective to learners.
- [Faster Teaching via POMDP Planning](https://onlinelibrary.wiley.com/doi/10.1111/cogs.12290): hidden state and sequential decision-making in teaching.
- [MathTutorBench, EMNLP 2025](https://aclanthology.org/2025.emnlp-main.11/): evaluating teaching separately from problem-solving ability.
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses): background for the Responses structured-output interface.
- [GitHub Pages documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site): distinguish source hosting from running a dynamic backend.

These references do not establish this project's effectiveness. Multiple roles, high model problem-solving accuracy, or successful simulated-student responses do not demonstrate improved retention in real learners.
