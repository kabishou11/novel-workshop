# 调研：把论文和产品思路用到长篇，而不是照抄框架

| 一手资料 | 借用 | 不照搬 |
|---|---|---|
| [Re³（EMNLP 2022）](https://aclanthology.org/2022.emnlp-main.296/) | 先总体计划，续写时反复注入当前剧情状态，出稿后单独审改 | 不用论文里的长度与评委分数承诺长篇追读效果 |
| [DOC（作者论文与开源代码）](https://github.com/yangkevin2/doc-story-generation) | 大纲颗粒到章节与场景，控制本章必须兑现的事件 | 不把大纲逐句扩写，也不需要其历史模型和 reranker |
| [Novelcrafter Codex 场景例子](https://www.novelcrafter.com/courses/codex-cookbook/codex-scenes) | 允许一场戏明确钉住角色、道具和规则，参考商业创作工具的颗粒度 | 不依赖该 SaaS，不复制它的实现、条款或用户数据 |
| [SillyTavern World Info（项目官方说明）](https://github.com/SillyTavern/SillyTavern-Docs/blob/main/Usage/worldinfo.md) | 人名、别称、物件标签匹配相关条目 | 关键词命中不能越过章节与角色授权 |
| [LongMemEval（ICLR 2025）](https://proceedings.iclr.cc/paper_files/paper/2025/hash/d813d324dbf0598bbdc9c8e79740ed01-Abstract-Conference.html) | 分开“写入、检索、阅读”；把时间、覆盖、未知和证据变成测试 | 它是聊天长时记忆基准，不是小说读者留存测试 |
| [Lost in the Middle（TACL 2024）](https://aclanthology.org/2024.tacl-1.9/) | 不把几十章全塞进去；关键约束置于紧凑、明显的位置 | 论文不证明这套排序最适合所有小说或所有模型 |
| [SQLite FTS5 官方文档](https://www.sqlite.org/fts5.html) | 未来可用作可重建的二级索引 | 三元 tokenizer 无法天然保障“两字人名”命中；现在用字符串标签与中文二元片段，不先引入 DB |

## 首版技术决策

- **Git + Markdown + JSON/JSONL 是权威数据**：每本书独立 ID，状态和证据随正文同版本。没有共享向量库、聊天记录或模型训练数据。所有工具代码均为这里写的标准库实现。
- **过滤后检索**：按章号与状态过滤 → 同键取目标章前有效的最新版 → 过滤可见性 → 必需钉住 → 中文字片段、标签、伏笔期限打分 → 字符预算。字数不是 token 数；按使用的模型保留输出空间。
- **解释优先**：引用短原句和相对路径，不因相关性低就丢掉必需事实；预算放不下立即失败，不悄悄截断规则。别名作为明确 tags；同义推理能力有限。
- **什么时候加向量**：先收集真实章节中“同义词没找到的条目”，做带证据的 Recall@k；只在相同授权过滤内跑 BM25/向量混合与 RRF。只增加检索召回，不把合并结果当正典。未获明确许可，不把私稿发 embedding 服务。
- **什么时候用多 Agent**：先用手工分角色作为基线，只有策划、写手、连续性审稿的责任和输入能分离时才引入并行。记忆批准权不交给任何模型。
