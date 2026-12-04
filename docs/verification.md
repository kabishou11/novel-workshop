# 自测与人工核对

本文记录最近一次自测的命令、退出码与关键输出，便于任何人复跑核对。

- 记录日期：2026-12-04
- 环境：macOS（arm64），ripgrep 15.2.0
- 约定：命令都在仓库根目录执行；输出里的本机路径替换成了 `/path/to/…`
- 没有安装 pytest 也能完成第 1、3、4、5、6 节

示例书的人名、地名与情节均为示例，非正典。示例书的单章字数下限只有 150 字，是演示用的玩具级下限；正式书请勿沿用。

## 1. 一键自测

```sh
python3 scripts/selftest.py
```

```text
novel-workshop 自测  Python 3.9.6
[1/4] 测试集：通过（Ran 112 tests in 7.244s；OK；7.3 秒）
[2/4] 命令行烟雾：通过（7 条命令的退出码依次为 0 0 0 2 0 0 0；0.4 秒）
[3/4] 不依赖 dsh 的一章攻防：通过（OK ['REVISE', 'ACCEPT'] locked；0.1 秒）
[4/4] 公开文本自查：通过（0 处违规；0.0 秒）
全部通过。
```

四个步骤分别是：

1. 测试集（标准库 `unittest`，不需要 pytest）。
2. 命令行烟雾：`init` → `status` → `run`（一章攻防）→ `lock`（不带确认语，应被拒绝）→ `lock` → `status` → `demo`。
   第三条命令之后那条被拒绝的锁定，退出码应当是 2。
3. 在屏蔽了 dsh 相关导入的进程里再跑一遍一章攻防。
4. 公开文本自查：禁词、专属词、密钥样式、本机路径、示例标注、玩具级字数下限的提醒。

同一份代码在五个 Python 版本上的结果（耗时数字每次不同，其余各行一致）：

| Python | 结果 |
|---|---|
| 3.9.6 | 112 项通过；四步全部通过 |
| 3.10.21 | 112 项通过；四步全部通过 |
| 3.11.16 | 112 项通过；四步全部通过 |
| 3.12.14 | 112 项通过；四步全部通过 |
| 3.13.15 | 112 项通过；四步全部通过 |

推送之后，仓库的 selftest 工作流会在 Linux 上对同样的五个版本再跑一次 `python scripts/selftest.py`；
结果以仓库 Actions 页面的记录为准，本文不预先声明。
工作流把 runner 固定在 `ubuntu-24.04`：Python 3.9 的预编译包止于 24.04，在 `ubuntu-latest`（现在是 26.04）上装不了 3.9。

## 2. 测试集

```sh
python3 -m pytest -q
```

```text
112 passed in 7.32s
```

| 文件 | 项数 | 覆盖什么 |
|---|---|---|
| `test_state_machine.py` | 14 | 四状态与合法跳转；串行规则；确认语逐章对应；正文被改动的检测；未决阻断项；持久化 |
| `test_checks.py` | 11 | 字数两种口径；禁忌词；开篇；重复与短语反复；数字提取与登记 |
| `test_outline.py` | 8 | 大纲解析；章号回退；变动字段的写法与报错 |
| `test_ledger.py` | 8 | 机器表查找（含同名标题）、追加、更新；单元格清理；落账与幂等 |
| `test_audit.py` | 13 | 写前清单拦什么；草稿核对报什么；上次出场；账本摘录 |
| `test_workshop.py` | 14 | 一章攻防烟雾（无 dsh）；轮次上限与 ESCALATE；写前拦截；上下文末两项固定；锁定、退回、提交、解锁、导出 |
| `test_cli.py` | 17 | 真实入口的退出码；`--book` 两种写法；`check`；`doctor`；两个演示场景与回执的确定性；演示副本的清理 |
| `test_model_backend.py` | 9 | 本机桩服务上的请求格式、响应解析、错误处理；一轮完整的攻防；读型清单无法解析时不算通过 |
| `test_dsh_adapter.py` | 8 | 桩程序上的调用与解析；找不到 dsh 时的报错；核心不导入 dsh |
| `test_skills.py` | 5 | 技能格式与内容边界；模板配置与十一张机器表 |
| `test_public_text.py` | 5 | 公开文本自查；示例标注；玩具级下限的提醒；示例书目录里没有运行产物 |

## 3. 一章攻防：演示与回执

```sh
novel-workshop demo
novel-workshop demo --scenario escalate
```

演示把示例书复制到临时目录，在副本上逐步执行命令，并核对每一步的退出码。
不带 `--workdir` 时，副本在演示成功后即清理（`--keep` 可以保留）；中途失败时保留，便于排查。
下面是 `escalate` 场景的核心片段（副本的第 2 章大纲被故意注入了一条「信息越权」的节拍）：

```text
$ novel-workshop --book <示例书副本> run --chapter 2 --json
[退出码 0]
  攻防 第 1 轮 REVISE → 第 2 轮 ESCALATE
    第 1 轮（210 字）防御方：3 条
      - [阻断] 信息越权：受限知识「K-001」到第3章才解锁，正文却出现了关键词「姓沈」
      - [阻断] 信息越权：受限知识「K-001」到第3章才解锁，正文却出现了关键词「幸存者」
    第 2 轮（210 字）防御方：3 条
      - [阻断] 信息越权：受限知识「K-001」到第3章才解锁，正文却出现了关键词「姓沈」
      - [阻断] 信息越权：受限知识「K-001」到第3章才解锁，正文却出现了关键词「幸存者」
  结果：ESCALATE；轮次已达上限（2 轮），仍有阻断项 2 条：信息越权（防御方）；带着问题清单进入人工确认
  状态：pending_review；正文 210 字写入 chapters/002.md；人工核对清单 31 行

$ novel-workshop --book <示例书副本> lock --chapter 2 --confirm 锁定第2章
[退出码 2]
  错误：第 2 章还有 2 条未决的阻断项，不能直接锁定：
    - [信息越权] 受限知识「K-001」到第3章才解锁，正文却出现了关键词「姓沈」
    - [信息越权] 受限知识「K-001」到第3章才解锁，正文却出现了关键词「幸存者」
  先退回修订（send-back）；确认接受这些问题时，加 --accept-issues（会记入流转历史与作者决策日志）。

$ novel-workshop --book <示例书副本> send-back --chapter 2 --reason 渡伯不能在这里自述身世：删去越权的节拍
[退出码 0]
已退回第 2 章重写。理由会进入下一轮的写作上下文。
```

恢复大纲原稿后重跑，第 2 章第 1 轮即 `ACCEPT`，随后锁定并把时间线、读者已知、伤病、摘要目录、交接条目写入账本。

`accept` 场景在第 2 章进入待审之后，演示了串行规则：

```text
$ novel-workshop --book <示例书副本> run --chapter 3
[退出码 2]
  错误：上一章（第 2 章）尚未锁定（当前「待审」）。默认逐章串行：上一章锁定之后才能开下一章。…
```

回执：

| 场景 | 逐步核对的命令数 | 第 1 章 | 第 2 章 | 汇总摘要值 |
|---|---|---|---|---|
| `accept` | 6 | 已锁定 | 待审 | `136d336ea1a977023438c722fe59cbaf2a8927a435aeba0b40ddf53399860ec8` |
| `escalate` | 9 | 已锁定 | 已锁定 | `fe922afd0c556008342b88195cdb9322fbc3d5b1e22ce676d7983e9920c00d08` |

汇总摘要值只取决于各章的状态与正文，不含时间戳。本地替身的输出是确定的，
所以在示例书与本地后端不变的前提下，你在自己的机器上运行 `novel-workshop demo`，应当得到相同的汇总摘要值。
示例书、默认配置或流程有任何改动，回执都会变。

## 4. 不安装 dsh

- 自测的第 3 步在屏蔽了 dsh 相关导入的进程里完成一章攻防并锁定：`OK ['REVISE', 'ACCEPT'] locked`。
- 测试 `test_core_never_imports_dsh` 断言跑完一章之后 `sys.modules` 里没有任何 dsh 相关模块。
- 环境里没有 `dsh` 时显式选择这个后端：

  ```text
  $ novel-workshop --book /path/to/my-book run --chapter 1 --backend dsh
  错误：dsh 适配层初始化失败：没有找到 dsh 可执行文件（dsh）。核心与命令行不需要它：默认后端是 local；…
  ```

  退出码 2，状态文件不被创建；随后不带 `--backend` 的同一条命令正常完成。

## 5. 安装之后

在仓库之外新建虚拟环境安装，确认模板、技能、示例与适配层都随包分发：

```sh
python3 -m venv /path/to/venv
/path/to/venv/bin/python -m pip install /path/to/novel-workshop
cd /tmp
/path/to/venv/bin/novel-workshop --version
/path/to/venv/bin/novel-workshop doctor
/path/to/venv/bin/novel-workshop demo
/path/to/venv/bin/novel-workshop demo --scenario escalate
```

```text
novel-workshop 0.1.0
数据目录：正常（templates/、skills/ 可用）
技能：xianxia（仙侠）、xuanhuan（玄幻）
后端 local（本地替身（不调用外部服务））：可用；不需要网络或密钥
后端 model（模型服务（chat/completions 请求格式））：未配置（需要环境变量 NOVEL_WORKSHOP_MODEL_BASE_URL、NOVEL_WORKSHOP_MODEL_NAME）
后端 dsh（deepseek harness headless（可选适配层））：未检测到 dsh 可执行文件；不需要它
```

两个演示场景的汇总摘要值与第 3 节记录的一致。

## 6. 公开文本自查

规则在 `tests/public_text.py`，`python3 scripts/selftest.py` 的第 4 步会执行同样的规则。
禁词与专属词的清单不在本文里复述；下面命令里的 `<…>` 是占位。

```sh
# 整词匹配，大小写不敏感，汉字相邻也算整词
rg -n -i --pcre2 --glob '!.git/**' '(?<![0-9A-Za-z_])(<禁词一>|<禁词二>|…)(?![0-9A-Za-z_])' .
# 另一部作品的专属词
rg -n --glob '!.git/**' '<专属词>' .
# 私有项目标识、密钥样式、本机路径
rg -n -i --glob '!.git/**' '<私有标识>' .
rg -n --glob '!.git/**' -e 'gh[pousr]_[A-Za-z0-9]{20,}' -e 'github_pat_[A-Za-z0-9_]+' -e 'sk-[A-Za-z0-9]{20,}' -e 'AKIA[0-9A-Z]{16}' -e 'BEGIN [A-Z ]*PRIVATE KEY' -e 'Bearer [A-Za-z0-9._-]{24,}' .
# 本机绝对路径与账号名（字面量同样是占位；实际的前缀见 tests/public_text.py 的 LOCAL_PATH_PATTERNS）
rg -n -F --glob '!.git/**' -e '<本机用户目录前缀>' -e '<本机账号名>' -e '<系统临时目录前缀>' .
```

2026-12-04 的结果：以上各条均无命中（`rg` 退出码 1）。

另外盘点过仓库里的全部 URL：只有本仓库的 GitHub 地址、`example.invalid` 占位地址，以及测试里本机桩服务的 `127.0.0.1`。
把匹配放宽到子串时，禁词只会作为普通英文单词的一部分出现（例如 `raise`、`main`、`detail`、`fullmatch`）。

## 7. 人工核对

脚本判不了的部分，只能由作者对照账本核对。工具在每一次交付时都会打印人工核对清单：

- 连贯性九条：时间衔接、人物位置与状态、知识边界、力量体系、地理与制度、数字、伏笔、钩子、正典。
- 信息层次四问：读者此刻知道什么；每个角色知道与误信什么；误信是否在推动选择；叙述是否越界。
- 攻防未决问题。
- 锁定后将写入账本的事项。

脚本不作判断，只负责在交付之前把清单完整打印出来，并且在你确认之前不锁定任何一章。

## 8. 没有验证的部分

- 没有对接过任何真实的模型服务。`--backend model` 只在本机的桩服务上验证了请求格式、响应解析与流程；提示词的效果没有评估。
- dsh 适配层没有在真实安装的 deepseek harness 上运行过，只用桩程序验证了调用与解析。
- 没有在这台机器之外的系统上手动运行过；Linux 上的结果以 Actions 页面的记录为准，Windows 没有验证过。
- 尚未被用来写完成名书。
