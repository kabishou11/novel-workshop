# 书目录说明

这个目录由 `novel-workshop init` 生成。它是你这本书的工作目录，建议纳入版本管理。

```text
book.json     配置：书名、主角、字数下限、禁忌词、轮次上限……（键的含义见其中的 _notes）
state.json    章节状态，由工具维护，不要手改（首次运行后出现）
outline/      全书总纲（premise.md）与逐章大纲（chapters/001.md……），格式见 outline/README.md
ledger/       十一本账本，每本开头都写了「这本账管什么」
chapters/     章文件，一章一个（001.md……），首行是「第N章 标题」（首次运行后出现）
drafts/       攻防过程留痕：每章、每次、每轮的草稿与报告（首次运行后出现）
```

## 一章的流程

1. 写这一章的大纲：`outline/chapters/NNN.md`。人物、地点、境界先登记进账本，再写进大纲。
2. `novel-workshop --book <书目录> run --chapter N`
   打印写前清单，走一轮到数轮攻防，把正文写进 `chapters/NNN.md`，停在「待审」，打印人工核对清单。
3. 你通读正文，对照人工核对清单逐条核对。
4. 满意：`novel-workshop --book <书目录> lock --chapter N --confirm 锁定第N章`。
   要改：`novel-workshop --book <书目录> send-back --chapter N --reason "……"`，改完大纲或账本再跑一次。

默认逐章串行：上一章锁定之后才能开下一章。一章一确认：只有你本人执行 `lock` 才能把一章变成正典。
