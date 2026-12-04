# Novel Workshop｜长篇小说工作区

每本书独立保存；同一套工具可用于写任何一本。没有模型 SDK、账号、数据库服务或 API 密钥依赖。Python 3.10+ 即可运行。仓库里有未发表的小说、剧情和作者底牌，应保持私有。

## 拉取就能开始

1. 克隆仓库并打开根目录。告诉你的写作 Agent：**“读 AGENTS.md，只操作 books/claim-your-city，按第二章场景计划续写，不提交正典。”**
2. 检查并生成上下文。示例第一章是已交付的工作稿，而非锁定正典，故示例显式启用 `--include-working`：

```sh
python3 workbench.py lint --book claim-your-city
python3 workbench.py pack --book claim-your-city --chapter 2 --include-working
python3 -m unittest discover -s tests -v
```

3. 能操作 Git/文件和终端的 Agent 可按这个流程做。只支持聊天的工具，手动给它包和 [写作指令](prompts/write.md)，不必上传整库。如果不希望未发表内容进外部模型，把上下文交给本地模型；**工具本身不联网、不调用模型，外部 Agent 是否上传文件由它的设置与权限决定。**

## 新开一本

```sh
python3 workbench.py new-book --book second-book --title "新书名"
```

填 `books/second-book/canon.md`、场景计划和记忆。字段与真实样例见 [002.json](books/claim-your-city/scenes/002.json) 和 [工作手册](docs/WORKFLOW.md)。已存在的书不会被覆盖；默认不自动选择书。不同书不要互相读稿，确实要比较时另行授权。需要保密隔离时，把 Agent 的文件访问范围也限制到书目录与通用工具：同一 Git 仓库对拥有克隆权限的人不是权限隔离。

## 从哪看创作和技术

- [《请认领你的城》第一章](books/claim-your-city/chapters/001.md)：工作稿。
- [创作总册](books/claim-your-city/author-plan.md)：主线、前三章、首卷及终局剧透。不要当作发生过的剧情。
- [工作手册](docs/WORKFLOW.md)：开书、写章、审稿、审记忆、纳入正典。
- [技术选型与出处](docs/RESEARCH.md)：采用什么、没有照搬什么、什么时候才需要升级。

不自动续写、不自动发布、不自动把草稿当正典，也不承诺签约。小说质量由真实读者试读和作者审稿检验；测试覆盖的是软件行为和上下文边界。
