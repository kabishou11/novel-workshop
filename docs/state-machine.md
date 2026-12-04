# 章节状态机

每一章只有四个状态。本文说明哪些跳转合法、哪些会被拒绝、作者的确认怎样起作用，以及状态文件里记了什么。
角色与攻防见 [architecture.md](architecture.md)。

## 1. 四个状态

| 状态 | 中文 | 含义 |
|---|---|---|
| `pending` | 待写 | 已有大纲（或尚未登记），还没动笔 |
| `in_progress` | 写作中 | 正在攻防；中断后再跑仍是这个状态 |
| `pending_review` | 待审 | 攻防结束，等作者说话 |
| `locked` | 已锁定 | 作者确认，成为正典；账本已写入 |

校验失败不是一种状态。它记在该章记录的 `open_issues` 里，章节本身照常进入待审。
这样状态永远只有四个，「作者确认才锁定」这条线也不会被绕过。

## 2. 合法跳转

| 从 | 到 | 动作 | 谁来做 | 条件 |
|---|---|---|---|---|
| `pending` | `in_progress` | `start` | 编排层 | 上一章已锁定，且没有别的章在写作中或待审 |
| `in_progress` | `pending_review` | `submit` | 编排层 | 攻防结束（ACCEPT 或 ESCALATE），附未决问题清单与这一稿的摘要值 |
| `pending_review` | `locked` | `lock` | 作者 | 确认语与章号一致；正文与被审阅稿一致；没有未决的阻断项（或明确接受） |
| `pending_review` | `in_progress` | `send_back` | 作者 | 写明理由 |
| `in_progress` | `pending` | `withdraw` | 作者 | 写明理由 |
| `locked` | `in_progress` | `unlock` | 作者 | 确认语与章号一致，并写明原因 |

对写作中的章再次执行 `run`，状态不变，只在流转历史里记一笔「继续」。

### 会被拒绝的情况

| 想这么做 | 结果 |
|---|---|
| `pending` 直接 `locked` | 拒绝：跳过了起草、攻防与作者确认 |
| `in_progress` 直接 `locked` | 拒绝：跳过了作者确认 |
| 对 `locked` 的章执行 `run` | 拒绝：先 `unlock` |
| 对 `pending_review` 的章执行 `run` | 拒绝：先 `lock` 或 `send-back` |
| `lock` 不带确认语 | 拒绝 |
| 用「锁定第3章」去锁第 4 章 | 拒绝 |
| 上一章未锁定时开下一章 | 拒绝，除非显式加 `--allow-previous-unlocked` |
| 另有一章在写作中或待审时开新章 | 拒绝：默认同一时间只写一章 |
| 编排层调用 `lock`、`send_back`、`withdraw`、`unlock` | 拒绝：这些动作只属于作者 |

被拒绝的命令以退出码 2 结束，并说明原因。

## 3. 串行是默认

- 上一章没有锁定时，`run` 下一章会被拒绝。
- 确实需要（例如两条线各自推进），加 `--allow-previous-unlocked`。这是非默认参数：
  它会写进流转历史与作者决策日志，并在写作上下文里提醒主笔「上一章尚未锁定，结尾原文不是正典」。
- 它不会绕过「同一时间只写一章」。

## 4. 作者的确认

### 确认语

```sh
novel-workshop --book /path/to/my-book lock --chapter 3 --confirm 锁定第3章
```

确认语由动词加章号组成，一章一语。它必须与要锁定的章号完全一致，
所以不存在能一次确认多章的写法，也不存在全局的「全部同意」开关。
在交互终端里省略 `--confirm` 时，程序会要求当场原样输入这句话；不是交互终端时直接拒绝。

### 确认的是被审阅的那一稿

进入待审时，状态文件记下章文件的 SHA-256。锁定时重新计算：

- 一致：正常锁定。
- 不一致（你在待审之后改过正文）：需要 `--accept-edits`。工具会对当前文件重跑机械校验；
  改动若引入了阻断项（例如字数不足或出现了禁忌词），还需要 `--accept-issues`。
- 每一种例外都写进流转历史与作者决策日志。

### 未决的阻断项

轮次用尽后仍有阻断项时，这一章是带着清单进入待审的。此时锁定需要 `--accept-issues`，
表示你读过这份清单并决定接受。否则先 `send-back`，修订后重跑。

### 退回、撤回、解锁

三个动作都必须写理由（`--reason`）。`send-back` 的理由会进入下一轮的写作上下文，主笔能看到。
`unlock` 另需确认语「解锁第N章」；解锁之后账本怎么处理见 [ledger.md](ledger.md)。

## 5. 状态文件

`state.json` 放在书目录根部，由工具维护，不要手改。内容：

```json
{
  "version": 1,
  "chapters": {
    "1": {
      "state": "pending_review",
      "title": "青溪渡",
      "rounds": 2,
      "runs": 1,
      "reviewed_sha256": "…",
      "reviewed_round": 2,
      "open_issues": [],
      "accepted_issues": [],
      "send_back_reason": "",
      "posted": {"resources": {"铜钱": -3.0}},
      "updated_at": "…"
    }
  },
  "history": [
    {"at": "…", "chapter": 1, "from": "pending", "to": "in_progress", "action": "start", "actor": "workshop", "note": ""}
  ]
}
```

（示例，非正典。）

- `reviewed_sha256`：进入待审时那一稿的摘要值。
- `open_issues`：随稿进入待审的问题；阻断项未处理时不能直接锁定。
- `accepted_issues`：作者明确接受过的阻断项。
- `posted`：这一章锁定时已经写入账本的资源增减，用来保证重新锁定时不重复入账。
- `history`：每一次流转，谁、什么时候、从什么状态到什么状态、为什么。

## 6. 把已经在写的书纳入管理

没有一键导入。步骤：

1. `novel-workshop init` 建一个书目录，把已有的章节放进 `chapters/001.md`、`002.md`……首行写「第N章 标题」。
2. 补账本。至少把最近一卷的人物、时间线、伏笔、读者已知补齐。
3. 为每一章写一份大纲（`outline/chapters/NNN.md`），把这一章产生的变动登记在字段里。
4. 从第 1 章起逐章执行 `submit --chapter N`，再 `lock --chapter N --confirm 锁定第N章`。
   已经定稿的章如果被校验出阻断项（例如字数不足、出现了禁忌词），而你确认它就是定稿，用 `--accept-issues`。

账本不会根据旧正文自动回填；第 2 步只能手工做。
