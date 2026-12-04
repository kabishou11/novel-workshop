# examples

这里放示例书。示例书是为了让流程可以核对而写的样本，**全部内容均为示例，非正典**：
人名、地名、势力、情节、账本条目都是为演示现写的，不代表任何正式作品。

## sample-book

一本三章的仙侠小样本，配合 `novel-workshop demo` 使用。说明见 [sample-book/README.md](sample-book/README.md)。

- 单章字数下限只有 **150 字**，是玩具级下限，只为让演示尽快跑完。**正式书请勿沿用**。
- 第 1 章的节拍里故意保留了一个禁忌词，用来演示第 1 轮被打回、第 2 轮修订通过。

## 运行

```sh
novel-workshop demo                    # 把示例书复制到临时目录再跑，不改这里的文件
novel-workshop demo --scenario escalate
```

不要直接在本目录上执行 `run`、`lock` 等命令：它们会把正文、状态和账本写进书目录。
