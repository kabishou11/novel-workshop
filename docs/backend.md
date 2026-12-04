# 可选后端

**不安装任何可选后端也能用。** 核心库与命令行的默认后端是 `local`：不联网，不需要密钥，
输出完全确定。全部测试、`scripts/selftest.py` 与 `novel-workshop demo` 都只用 `local`。

无论选哪个后端，下面这些环节都在本地、按确定性规则逐轮执行，不随后端变化：

- 防御方的账本核对（写前清单与草稿核对）
- 文风校验的机械校验
- 裁决
- 状态机、作者确认、锁定时的落账

后端只影响「读型」的部分：起草、攻击方的判断、防御方与文风校验需要读懂上下文才能提出的补充问题。

| 后端 | 选择方式 | 需要什么 | 验证程度 |
|---|---|---|---|
| `local` | 默认 | 无 | 测试完整覆盖 |
| `model` | `--backend model` | 一个接受常见 chat/completions 请求格式的模型服务 | 请求、解析与一轮完整攻防，只在本机的桩服务上验证过 |
| `dsh` | `--backend dsh` | deepseek harness | 只用桩程序验证过调用与解析；未在真实 dsh 上运行 |

`novel-workshop doctor` 报告各个后端在当前环境里是否可用。

## local（默认）

本地替身，输出确定：

| 角色 | 本地实现做什么 |
|---|---|
| 主笔 | 把章节大纲的「节拍」逐条接成段落。收到禁忌词问题时，按条删去该词后重交。**产出的是占位稿，不是小说** |
| 攻击方 | 两条固定规则：空话套话；结尾是否落实了大纲登记的钩子 |
| 防御方 | 对照账本的机械核对，并生成待落账事项 |
| 文风校验 | 机械校验与段落指标 |
| 裁决 | 固定规则 |

它存在的意义是让流程可以被核对：同样的输入永远得到同样的输出，所以演示有稳定的回执，
测试有确定的断言。

## model（模型服务）

### 配置

三个环境变量：

| 变量 | 必需 | 说明 |
|---|---|---|
| `NOVEL_WORKSHOP_MODEL_BASE_URL` | 是 | 服务地址，例如 `https://model.example.invalid/v1`；程序在后面拼上 `/chat/completions` |
| `NOVEL_WORKSHOP_MODEL_NAME` | 是 | 模型名 |
| `NOVEL_WORKSHOP_MODEL_API_KEY` | 否 | 密钥；不需要密钥的服务可以不设 |

```sh
export NOVEL_WORKSHOP_MODEL_BASE_URL=https://model.example.invalid/v1
export NOVEL_WORKSHOP_MODEL_NAME=your-model
export NOVEL_WORKSHOP_MODEL_API_KEY=…
novel-workshop --book /path/to/my-book run --chapter 1 --backend model
```

不绑定任何具体厂商：只要服务接受下面这样的请求并返回对应的结构。

```json
{
  "model": "your-model",
  "stream": false,
  "messages": [
    {"role": "system", "content": "角色说明与硬性要求"},
    {"role": "user", "content": "写作上下文"}
  ]
}
```

响应取 `choices[0].message.content`。

### 各角色怎样用它

| 角色 | 系统提示 | 输出 | 本地兜底 |
|---|---|---|---|
| 主笔 | 角色卡与硬性要求：只输出正文，不输出标题、解释与围栏 | 一段文本；程序去掉围栏与误带的章标题 | 字数、禁忌词、开篇等机械校验照常执行 |
| 攻击方 | 找破绽、注水、设定矛盾、信息越权；确有把握的硬伤才标阻断 | `{"issues": [...]}` | 交不出可解析的清单，记一条阻断级的流程问题 |
| 防御方 | 重点看「谁凭什么知道」、时间衔接、物件与伤病 | 同上 | 账本的机械核对照常执行 |
| 文风校验 | 在机械校验之外对照文风规范审读节奏与用词 | 同上 | 机械校验照常执行 |
| 裁决 | 不使用模型 | — | 固定规则 |

### 应该知道的事

- **写作上下文的最后两项是原文。** 文风范例与上一章结尾原文排在所有表格与清单之后，与写前清单的顺序一致。
- **严重程度由提出方标注。** 裁决照单执行。标注偏严时多出的轮次会消耗上限；偏松时问题以提醒进入待审清单。
- **每一轮是四次请求。** 主笔、攻击方、防御方、文风校验各一次；轮次上限（默认 2）决定一章最多几轮。轮次上限、账本摘录的截取长度（`context.excerpt_limit`）
  与上一章结尾的字数（`context.ending_chars`）都可以在 `book.json` 里调。
- **验证程度。** 测试用本机的桩服务验证了请求格式、响应解析、错误处理，以及用这个后端走完一章攻防。
  没有对接过任何真实的模型服务；提示词的效果没有经过评估。

## dsh（deepseek harness）

可选适配层在 `adapters/deepseek_harness/`。它不是 dsh 插件，也不是运行前提；
只有显式选择 `--backend dsh` 时才会被装载，装载失败只影响这一个后端。

它按 deepseek harness 公开文档里 headless 模式的用法，经子进程取回一段文本，
其余角色分工与 `model` 后端相同。实现依据、已验证与未验证的事项，见 [adapters/deepseek_harness/README.md](../adapters/deepseek_harness/README.md)。
