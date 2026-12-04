# deepseek harness（dsh）适配层 · 可选

> **不安装 dsh 也能用。** 核心库与命令行的默认后端是 `local`，全部测试与 `novel-workshop demo` 都不需要 dsh，
> 也不需要网络或密钥。本目录只有在你显式选择 `--backend dsh` 时才会被装载。

## 它是什么

一个很薄的可选后端：把 deepseek harness 的 headless 模式当作「取一段文本」的途径。
在这个后端下，五个角色的分工不变：

| 环节 | 谁来做 | 是否依赖 dsh |
|---|---|---|
| 起草 | 模型主笔（提示词由本仓库给出，文本由 dsh 取回） | 是 |
| 攻击方（读型） | 提示词 + dsh | 是 |
| 防御方的账本核对 | 本地确定性规则 | 否 |
| 文风校验的机械校验 | 本地确定性规则 | 否 |
| 文风校验（读型） | 提示词 + dsh | 是 |
| 裁决 | 本地固定规则 | 否 |
| 状态机、锁定、落账 | 本地 | 否 |

## 怎么启用

1. 按 deepseek harness 的公开说明安装并配置 `dsh`（公开仓库的 `README.md` 与 `docs/cli-help.md`）。
2. 确认 `dsh --profile headless` 能在你的环境里跑通一个最小任务。
3. `novel-workshop --book <书目录> run --chapter N --backend dsh`

`novel-workshop doctor` 会报告有没有检测到 `dsh` 可执行文件。

## 实现依据

本适配层按 deepseek harness 公开仓库在标签 `dsh-v0.2.3-alpha.3` 处的下列文档编写：

- `docs/cli-help.md`、`packages/bundle/headless/README.md`：`dsh --profile headless <任务>`；任务可从标准输入读入；
  `--json` 输出逐行 JSON 事件，以 `final` 事件收束；退出码 0 表示任务完成，1 表示中止或出错。
- `packages/skill/skill-filesystem/README.md`：技能是带 `name`、`description` 两行元信息的 `SKILL.md`，
  放在 `<项目根>/.dsh/skills` 或 `<项目根>/.agents/skills` 下即可被发现。

## 已验证与未验证

| 事项 | 状态 |
|---|---|
| 未安装 dsh 时，核心库、命令行、一章攻防、全部测试照常可用 | 已验证（`python3 scripts/selftest.py`，测试里另有显式屏蔽 dsh 导入的用例） |
| 本适配层按预期的参数调用 dsh、解析逐行 JSON 事件、处理非零退出码 | 已验证，但对象是测试里的桩程序，不是真实的 dsh |
| 在真实安装的 dsh 上完成一章攻防 | **未验证** |
| headless 事件里除 `type`、`text`、`final.reason.kind` 之外的字段 | 公开文档未给出完整字段表，本适配层没有依赖它们 |
| 把 `skills/` 下的技能目录放进 `<项目根>/.dsh/skills` 之后被 dsh 发现 | 依据公开文档，未实际验证 |

上游把该版本标为预发布，并声明会有不兼容变更。dsh 升级之后，请先用 `doctor` 与一次 `run` 确认仍然可用。

## 不做什么

- 不实现 dsh 插件（npm 包与 `cordis.patch.yml`）：本仓库的流程、状态机与账本都在 Python 侧，不需要进 dsh 的插件体系。
- 不使用 dsh 的团队或子代理功能：攻防回路的调度、轮次上限与停止条件由本仓库的编排层掌握，是确定的、可核对的。
- 不把书目录交给 dsh 去读写：传给 dsh 的只有一段提示词；正文、账本与状态文件的写入都由本仓库完成。
