# Android2HarmonyAgent

将安卓应用转换为鸿蒙应用的多智能体系统。理解智能体阅读安卓工程并写出规格文档，生成智能体按版本实现鸿蒙代码，测试智能体在模拟器上验收；截图介绍与测试执行由临时子智能体完成。

磁盘上的 Spec 文档是智能体之间的共享内存。智能体之间不直接传长文，只通过 `send_message` 下达任务或发送版本结束信号，细节以工作目录中的文档为准。每次实验的对话、耗时、token 与阶段快照落在工作目录的 `_runs/` 下，智能体禁止读取该目录。

## 环境要求

- Python 3.10+（建议），依赖：`openai`
- Windows 上需要 **Git Bash**（`bash` 工具走 Git Bash，不再使用 PowerShell）
- 完整 convert/generate 还需要：
  - [DevEco CLI](https://developer.huawei.com/)（`devecocli` 在 Git Bash 的 PATH 中可用）
  - 已登录并可签名：`devecocli auth login`，项目侧完成过签名配置
  - 鸿蒙模拟器或真机（测试阶段安装、启动、点选 UI）

```bash
pip install openai
```

## 快速开始

API Key 不要写进代码。优先读环境变量 `A2H_API_KEY`，其次是项目根目录已 gitignore 的 `.env`，再其次是 `OPENAI_API_KEY`，也可用 `--api-key`。

```bash
export A2H_API_KEY=your_key          # Windows Git Bash
# 或 PowerShell: $env:A2H_API_KEY="your_key"
# 或在仓库根目录建立 .env：A2H_API_KEY=your_key

python main.py --work-dir examples/Landing
```

启动后进入交互命令：

| 命令 | 作用 |
|------|------|
| `convert` | 完整流程：理解 → Spec 门禁 → `devecocli create` 空鸿蒙工程 → 按版本生成并测试 |
| `analyze` | 只跑理解智能体，生成 `list.md` / `FuncSpec/` / `DevSpec.md` |
| `generate` | 假定文档已存在；默认接到最近一次 analyze 的 `_runs`（不新建目录），再建空鸿蒙工程并从 V1.0 开始版本循环 |
| `quit` | 退出 |

常用参数：

```text
--work-dir DIR          工作目录（内含 {项目名}_Android/）
--api-key KEY           覆盖环境变量中的 Key
--model NAME            默认 qwen3.6-plus
--base-url URL          OpenAI Chat Completions 兼容地址，默认 https://api.mmapi.wiki/v1
--reasoning-effort xhigh  推理强度，默认 xhigh（可选 none/minimal/low/medium/high/xhigh；max 视为 xhigh）
--api-timeout 3600        流式请求空闲超时秒数（xhigh 思考可能长时间无输出；0 表示不限制）
--no-thinking             关闭思考
--reuse                   从最新未完成的 _runs/{run_id} 续跑（不重建鸿蒙工程）
```

默认开启思考（thinking），推理强度为 `xhigh`。流式调用的空闲读超时默认 3600 秒；超时会自动重试两轮，避免工具执行成功后下一轮思考把整次 analyze 打断。

多设备时设置环境变量 `A2H_DEVICE`。

## 工作目录约定

```text
examples/Landing/
  Landing_Android/              安卓源码（只读，write/edit 禁止写入）
  Android_images/               可选，安卓截图
  Landing_Harmony/              运行时 create 出的空工程，再按版本填充（API Level 24）
  list.md                       理解阶段文件清单
  FuncSpec/
    overview.md                 项目概述
    pages/<页面类名>.md         每页一份
    navigation.md / api.md / resource_migration.md
    page_images/<截图>_intro.md 截图文字介绍
  DevSpec.md                    版本规划与验收标准
  ImplSpec.md                   各版本实现说明（生成写入）
  ProgSpec.md                   开发进展（生成边做边写）
  TestSpec/{version}.md         本版本用例
  TestReport/{version}.md       本版本测试报告
  PageMap.md                    跨版本组件坐标地图
  images/                       模拟器测试截图
  _runs/{run_id}/               一次实验的完整中间结果（智能体不可读）
```

每次新的 `convert` / `generate` 会把旧的 `{项目名}_Harmony/` 归档进当次 run 的 `harmony_prev/`，再 `devecocli create` 新建空工程，避免上次失败代码污染实验。`--reuse` 不会执行这一步。

## 多智能体总览

五个智能体，三类生命周期：

| 智能体 | 生命周期 | 职责 | 工具 |
|--------|----------|------|------|
| 理解 `code_comprehension` | 持久：一次 `analyze`/`convert` 共用一段对话 | 分析安卓、写规格 | read / write / glob / grep / edit / bash |
| 生成 `code_generation` | 每个版本新建一段对话 | 只实现当前版本 | 上述 + `deveco` + `send_message` → `code_test` |
| 测试规划 `code_test` | 每个版本新建一段对话；**同版本复测不换对话** | 写用例、安装启动、调度执行者、汇总 | 文档工具 + `deveco` + `send_message` → `code_test_executor` |
| 测试执行 `code_test_executor` | 每条用例新建、用完即弃 | 操作模拟器并判定单条用例 | read / glob / grep / `deveco_ui` |
| 截图介绍 `image_intro` | 每张安卓截图一个，用完即弃 | 看图写文字介绍 | read / write / glob |

系统提示词在仓库根目录 `prompts_*.md`。`{project_name}` / `{work_dir}` / `{version}` 在加载时替换。

协作只通过两条通道：

1. **磁盘文档**：FuncSpec、DevSpec、ImplSpec、ProgSpec、TestSpec、TestReport、PageMap。
2. **`send_message`**：`kind=task` 把对方拉起来跑一轮，工具结果是对方最后一轮回复；`kind=signal` 不进入测试智能体，只给生成侧回执 `Version-end signal received.`，调度器据此结束本版本。

```text
用户 convert / generate
        │
        ▼
   理解智能体 ──bash──► 截图介绍（并行、每图一个）
        │ 写出 list.md、FuncSpec/、DevSpec.md
        ▼
   Spec 门禁（硬门槛）
        │
        ▼
   运行时 create 空鸿蒙工程
        │
        ▼
   对 DevSpec 中每个版本 Vn.0
        │
        ├─ 新的生成对话
        │     写 ImplSpec / 编码 / lint+build
        │     send_message(kind=task) ──► 测试规划（同版本对话复用）
        │                                      │
        │                                      │ 写 TestSpec、deveco run、按序
        │                                      │ send_message(kind=task)
        │                                      ▼
        │                                 执行者（每用例一个新对话）
        │                                      最后一轮回复：PASS/FAIL/FLAKE
        │                                      │
        │     ◄──── 测试结论（仅 all passed 算通过）
        │     未通过：按 FAIL 的 TC 修复（每个错误最多 3 次）→ 再 lint/build → 选择性复测
        │
        └─ send_message(kind=signal) 版本完成或达修复上限
              进入下一版本（新的生成对话 + 新的测试对话）
```

## 入口命令与调度

### `analyze`

1. 预检（不要求 DevEco / 模拟器）。
2. 新建 `_runs/{时间戳}`。
3. 跑理解智能体。
4. 将该 run 标记为 `analyzed`，随后单独执行 `generate` 时默认沿用此目录。
5. Spec 门禁只打印，不阻断。

### `convert`

1. 预检（要求 DevEco）。
2. 新建 run，跑理解。
3. Spec 门禁**不通过则中止**，不创建鸿蒙工程、不进版本循环。
4. 归档旧鸿蒙工程并 `devecocli create`（bundleName 优先取 `FuncSpec/overview.md` 中的 applicationId / 包名）。
5. 按 `DevSpec.md` 的 `## V1.0`、`## V2.0` … 依次进入版本循环。

`--reuse` 时：加载最新未完成 run，不重建鸿蒙工程（若目录缺失则补 create），从第一个未完成版本续跑生成对话。

### `generate`

假定理解产物已在工作目录。若最新 run 处于「已 analyze、待 generate」，则不新建 `_runs`，直接接上；否则新建 run。随后硬门禁 → create 空工程 → 版本循环。

### 版本循环（调度器）

对每个版本：

1. 新建生成智能体对话，并**重置**测试智能体对话（换版本才重置；同版本内多次测试请求共用测试对话）。
2. 用户消息：「Please implement {version}」，并要求结束时 `kind=signal`。
3. 等待生成智能体跑完。结束状态来自 signal：`completed`（`{version} development complete`）或 `skipped`（`{version} repair limit reached, skip`）。
4. 快照 Spec 到 `_runs/.../artifacts/after_{version}/`，进入下一版本。
5. 全部版本结束后标记 run finished。

## 各智能体工作流程

### 1. 理解 `code_comprehension`

不读安卓截图原图，不改鸿蒙源码，不编译、不安装、不操作模拟器。

**阶段 1：探索并阅读源码**

- `glob("**/*", path="{项目}_Android")`，写出 `list.md`。
- 资源类只列目录；语义逻辑类逐文件列出，并以 `(unread)` 结尾。
- 按优先级批量 `read`。成功阅读后，工具会自动去掉 `list.md` 中对应的 `(unread)`。
- 本阶段结束前必须 `grep` `(unread)`；默认列出匹配行，有匹配则继续读，直到无匹配。

**阶段 2：overview 与截图介绍**

- 先写 `FuncSpec/overview.md`。
- 若 `Android_images/` 无图：overview 写明 “no Android screenshots”，进入阶段 3。
- 若有图：用 `bash` **按用户消息给出的命令**运行一次 `scripts/generate_image_intros.py`。该脚本为每张图拉起一个 `image_intro`，并行写出 `FuncSpec/page_images/<截图>_intro.md`。理解智能体禁止自行逐张打开截图。

**阶段 3：FuncSpec 与 DevSpec**

批量阅读截图介绍后写出页面规格、导航、API、资源迁移表，以及 `DevSpec.md`。版本标题为 `## V1.0 - 简述`、`## V2.0 - 简述`。V1.0 须可编译运行。验收标准只写截图可观察的结果，每版本不超过 6 条。

### 2. 截图介绍 `image_intro`

临时智能体。只读 `FuncSpec/overview.md` 与指定的一张截图，写入对应 intro。含弹窗时以被覆盖的主页面为准。无法判定则标「未分类」。

### 3. Spec 门禁

`convert` / `generate` 进入版本循环前检查：

- 存在 `list.md`，且无 `(unread)`
- 存在 `FuncSpec/overview.md`
- 存在至少一份 `FuncSpec/pages/*.md`
- 存在 `DevSpec.md`，且含 `## V1.0`

不通过则中止。`analyze` 只报告、不阻断。

### 4. 生成 `code_generation`

每个版本只实现用户消息指定的那一版。禁止再 `create` 工程、禁止改安卓树、禁止操作模拟器、禁止跨版本实现。资源用 `cp -r` 或自行编写 SVG/资源，禁止调用转换脚本。

**阶段 1**：阅读本版本 DevSpec、相关 FuncSpec、既有 ImplSpec/ProgSpec 与鸿蒙工程，将本版本实现说明追加到 `ImplSpec.md`。V1.0 须含可运行骨架、主页面及本版本资源。

**阶段 2**：实现某页前先 `read` 对应安卓截图。每完成一项即追加 `ProgSpec.md`，不得全部实现完再补写。

**阶段 3**：`deveco check_lint` → `deveco build`，失败则修复至通过。

**阶段 4**：`send_message(agent_name="code_test", kind="task")`。首次 `Run: full`；修复后再测用 `Run: retest`，并写明 `Changed files` / `Changed features/pages` / `Intended fixes`。复测只跑上一轮 FAIL 和 SKIPPED，已经通过的用例不再测试。

**阶段 5**：依据测试智能体最后一轮回复与 `TestReport/{version}.md` 的 Status 表。仅 `all passed` 视为通过（TestSpec 全部用例为 PASS，含上一轮 `carried` 的 PASS）。每个 FAIL 的用例编号（TC-n）算一个错误；同一 TC 再次失败仍是同一错误。对该 FAIL 若修复次数小于 3：修复后回到阶段 3，再请求**选择性复测**。已修满 3 次的 FAIL 不再改代码，报告里保留。ProgSpec 追加 `- [repair] TC-n attempt k/3: …`。剩余 FAIL 都是已达上限的 TC 时进入阶段 6 的 skip。

**阶段 6**：`kind=signal`。全部通过发 `{version} development complete`；达修复上限发 `{version} repair limit reached, skip`。测试智能体不会因 signal 再跑用例。回执仅为确认，不表示测试会话已清理。最终回复须原样包含上述句子。

### 5. 测试规划 `code_test`

不直接操作界面，不读不改鸿蒙 `.ets` / `.ts`，不执行 `build` / `check_lint`。

**阶段 1**：阅读本版本验收标准与实现文档。`TestSpec/{version}.md` 已存在时可按本版本修订，否则新写。只覆盖本版本页面；用例数量不宜过多，每条用例的步骤应限于二至五步；操作为点击、输入、滑动、返回；不可截图观察的条目改为「对应按钮可见」或删除。Toast 以及其它呈现时间短暂、旋即消失的界面效果不得作为步骤的界面期望，因其未必能被截图捕捉；若验收标准仅在于呈现此类效果，应改为可被截图稳定观察的界面状态，或略去该项。音视频等进度条不得安排点击定位或滑动测试，因进度条上的坐标难以准确取得。

**阶段 2**：每次收到测试任务都重新 `device_list` + `deveco run skip_build=true`（卸载、安装已有产物并启动），不得因应用已装而跳过。生成侧已编译，测试侧不再编译。

**阶段 3**：每次任务先按 `Run` 决定派哪些用例，再按 TestSpec 顺序一次一条调度执行者。`Run: full`（或尚无本版本结果）从 TC-1 跑完全部用例。`Run: retest` 只派上一轮 FAIL 和 SKIPPED；已经 PASS 的用例标 `carried`，不再派执行者，即使变更说明写到了它的页面。不要清空 `TestReport/{version}.md`，保持顶部 Status 表并按轮追加。PASS 则派集合中的下一例。FAIL 写入报告后继续其余已派用例：应用退出或无法恢复则 `run skip_build=true`，按各用例自己的初始状态继续；若后续用例依赖失败用例终态且该终态未到达，标 `SKIPPED (blocked by TC-n)`，独立用例继续。收到 FLAKE（黑屏）则重装并再派同一条 TC（该 TC 偶发重试最多 2 次），超过后记 FAIL `black screen (emulator)`。全部 TestSpec 用例结束（PASS / FAIL / SKIPPED，含 carried）后进入阶段 4。`PageMap.md` 只记到过的页面上可复用控件的中心点（导航、Tab、主按钮、列表入口），不记键盘键、滚动落点和一次性坐标。

**阶段 4**：全部用例结束（PASS / FAIL / SKIPPED）后，在**最后一轮回复**中输出：

```text
{version} testing complete.
Result: <all passed / X/Y passed>
Report saved to: TestReport/{version}.md
```

Y 为 TestSpec 用例总数，X 为 Status 中 PASS 数（含 carried）；SKIPPED 写在报告里。该回复作为生成侧 `send_message` 的工具结果。

### 6. 测试执行 `code_test_executor`

不写文件。应用已由规划侧安装并处于可操作状态。

**阶段 1**：阅读指定 TC 与 PageMap。

**阶段 2**：导航到用例初始页（Home/Back 或 PageMap 中心点；不可见则先滚动）。截图规则见阶段 3。

**阶段 3**：按步骤操作。优先 PageMap 中心点；没有则 `layout` 取矩形中心 `((x1+x2)/2, (y1+y2)/2)` 再操作。需要点击、滑动、输入或按键之后的图时，把 `screenshot_name` 和该操作放在同一次 `deveco_ui` 调用里，不要做完再补 `action=screenshot`。连续几次点击、滑动、输入或按键、只需要最后一屏时，用一次 `steps` 加一个 `screenshot_name`。不需要看到操作之后的屏幕就不传 `screenshot_name`。并没有这些操作、只要当前屏时，使用 `action=screenshot`。`layout` 只返回文本。滑动没动画面，或点错控件、点击无效果时，先 `layout` 再重试，每步最多 2 次；`layout` 里没有该控件则直接 FAIL。点中了但页面仍错、或应用退出时不重试。全黑、空白或无应用界面视为模拟器偶发，记 `FLAKE` / `black screen`。安卓截图作样式参考，容许少量差异。最后一轮回复输出该用例 PASS/FAIL/FLAKE、是否 layout 重试、判定用截图路径、发现的中心点。

## 工具说明

智能体不直接调用 `hdc uitest`、`hvigorw`、`codelinter`、`ohpm`（`key_event` 的 Home/Back 由 `deveco_ui` 内部走 `hdc`）。

| 工具 | 说明 |
|------|------|
| `read` | 读文本或图片。默认每文件 500 行，可用 `offset`/`limit` 续读；`file_paths` 可批量。禁止读 `_runs/` |
| `write` / `edit` | 写或精确替换。禁止写入 `*_Android/` 与 `_runs/` |
| `glob` / `grep` | 查找与正则搜索，跳过构建依赖目录与 `_runs/` |
| `bash` | Git Bash，多命令用 `&&`。cwd 为工作目录。理解阶段用来跑截图介绍程序；生成阶段用来 `cp -r` |
| `deveco` | `check_lint` / `build`（生成用）；`run` 固定卸载再安装启动，`skip_build=true` 时不编译（测试用）；`device_list` / `emulator_list` / `emulator_start` |
| `deveco_ui` | 仅执行者。一次调用完成点击、滑动、输入或 Home/Back；需要该操作之后的图时把 `screenshot_name` 放在同一次调用，不要做完再补 `action=screenshot`。连续的点击、滑动、输入或按键用 `steps`，只在最后一次操作后截一张。不需要看到操作之后的屏幕就不传 `screenshot_name`。并没有这些操作、只要当前屏时使用 `action=screenshot`。`layout` 只返回文本。点击用中心点 `((x1+x2)/2, (y1+y2)/2)`。PNG 写入 `{work_dir}/images/` |
| `send_message` | 跨智能体唯一通道。`kind=task` 启动对方；`kind=signal` 结束版本，不跑测试 |

`create` 不在工具里，由运行时在版本循环前执行。

## 实验记录与分析

每次 run 目录大致为：

```text
_runs/{YYYYMMDD_HHMMSS}/
  manifest.json          命令、模型、create 参数
  events.jsonl           只追加事件
  state.json             当前版本与调用栈
  metrics.json           耗时与 token：context_tokens 取该对象最后一轮 usage.total_tokens；output_tokens / reasoning_tokens / wall_ms / llm_rounds / tool_calls 为合计。agents 为智能体总计；versions 按版本（执行者再按用例）；image_intros 按截图
  agents/.../messages.jsonl
  agents/.../spans.jsonl 每轮 LLM 与工具调用（生成/测试按版本；执行者按版本+用例；截图介绍按图片）
  artifacts/             理解结束、每版本结束时的 Spec 快照
  harmony_prev/          被替换掉的旧鸿蒙工程
```

汇总一次实验：

```bash
python scripts/analyze_run.py --work-dir examples/Landing
python scripts/analyze_run.py --work-dir examples/Landing --run-id 20260912_153000 --csv metrics.csv
```

## 测试

不依赖模拟器和 DevEco，可在本机直接跑：

```bash
python -m unittest discover -s test -v
```

覆盖：文件工具、Git Bash、Android 树只读、工具注册表、`deveco_ui` 参数校验、Spec 门禁、RunStore、版本信号、提示词占位符、智能体 Profile、对话续跑修复等。

若要额外打一次真实 Chat Completions（需要 Key）：

```bash
export A2H_LIVE_MODEL_TEST=1
python -m unittest test.test_model.LiveModelTests -v
```

## 项目结构

```text
main.py                 入口
agents/                 五个智能体
coordinator/            版本循环与 send_message 路由
runtime/                RunStore、门禁、preflight、create 鸿蒙工程
core/tools/             工具实现
core/prompt_loader.py   加载 prompts_*.md
config/                 模型与每智能体 Profile
scripts/                截图介绍并行生成、run 分析
test/                   单元测试
prompts_*.md            系统提示词
```
