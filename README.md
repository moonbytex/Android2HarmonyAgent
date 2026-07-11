# Android-to-HarmonyOS Multi-Agent Conversion System

一个基于 Python 的多智能体系统，将 Android 项目自动转换为 HarmonyOS (HarmonyOS NEXT / ArkTS) 项目。

## 架构概览

```
┌─────────────────────────────────────────────────────┐
│                    User (REPL CLI)                   │
│                        │                             │
│                        ▼                             │
│           ┌─────────────────────────┐                │
│           │  Code Generation Agent  │  ◄── 主智能体  │
│           │     (Orchestrator)      │                │
│           └──────┬───────────┬──────┘                │
│                  │           │                       │
│        send_message  send_message                    │
│                  │           │                       │
│                  ▼           ▼                       │
│  ┌──────────────────┐  ┌──────────────────┐         │
│  │ Code Comprehension│  │   Code Test      │         │
│  │      Agent        │  │     Agent        │         │
│  │  (子智能体)        │  │   (子智能体)      │         │
│  └──────────────────┘  └──────────────────┘         │
└─────────────────────────────────────────────────────┘
```

三个智能体，各自拥有**独立的对话历史**。主智能体通过 `send_message` 工具向子智能体发送任务请求，子智能体同步执行并返回结果。

## 功能模块

| 模块 | 说明 |
|------|------|
| `config/model_config.py` | 模型配置：base_url、api_key、model、temperature 等，使用 OpenAI 兼容协议 |
| `config/agent_config.py` | 三个智能体的 system prompt 定义 |
| `core/conversation.py` | 会话管理：每个智能体独立的 `Conversation` 实例，通过 `ConversationManager` 集中管理 |
| `core/tools.py` | 文件操作工具：`read`、`write`、`glob`、`grep`、`edit` |
| `utils/streaming.py` | 流式响应处理：OpenAI SDK 的 streaming 封装，支持 tool_call 累积 |
| `agents/base_agent.py` | 智能体基类：tool-calling loop、流式输出、`send_message` 工具注入 |
| `agents/code_comprehension.py` | 代码理解子智能体：分析 Android 项目，生成 markdown 功能文档 |
| `agents/code_generation.py` | 代码生成主智能体：通过 `send_message` 调度子智能体，创建规格文档并生成鸿蒙代码 |
| `agents/code_test.py` | 代码测试子智能体：根据三份文档验证生成的鸿蒙项目（stub，待完善） |
| `agents/orchestrator.py` | 编排器：创建所有智能体，通过 `_wire_dispatch()` 连接主智能体与子智能体 |
| `main.py` | 入口：交互式 REPL，提供 `convert`、`chat`、`reset` 等命令 |

## 工具定义

智能体可调用的 5 + 1 个工具，与 Claude Code 内置工具名称和参数保持一致：

| 工具 | 参数 | 说明 |
|------|------|------|
| `read` | `file_path`, `offset`, `limit` | 读取文件内容，支持行范围 |
| `write` | `file_path`, `content` | 写入文件（自动创建父目录） |
| `glob` | `pattern`, `path` | 查找匹配 glob 模式的文件 |
| `grep` | `pattern`, `path`, `glob`, `type`, `output_mode`, `case_sensitive` | 正则搜索文件内容 |
| `edit` | `file_path`, `old_string`, `new_string` | 精确字符串替换文件内容 |
| `send_message` | `agent_name`, `prompt` | 向其他智能体发送任务请求（仅主智能体可用） |

## 工作流程

用户输入 `convert <project>` 后，主智能体自动完成以下流程：

1. **分析阶段**：主智能体通过 `send_message` 分发给 `code_comprehension` → 读取 Android 源码/清单/资源 → 生成 markdown 文档
2. **生成阶段**：主智能体读取理解文档 → 创建 `DevSpec.md`（版本化功能列表）和 `ImplSpec.md`（详细实现步骤）→ 生成鸿蒙项目代码
3. **测试阶段**：主智能体通过 `send_message` 分发给 `code_test` → 验证生成的鸿蒙项目是否符合规格 → 输出测试报告

所有文档和生成的代码保存在当前工作目录或其子目录下。

## 快速开始

### 安装依赖

```bash
pip install openai
```

### 运行

```bash
python main.py
```

配置项在 `config/model_config.py` 中修改。

### 命令行参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--api-key` | `""` | 模型提供商的 API Key |
| `--model` | `qwen3.6-flash` | 使用的模型名称 |
| `--base-url` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | API 兼容的基础 URL |
| `--work-dir` | `.` | 智能体的工作目录 |
| `--temperature` | `0.7` | 模型温度 |

### 交互命令

```
=============================================================
  Android-to-HarmonyOS Multi-Agent Conversion System
=============================================================
Commands:
  convert <project>  - 将 Android 项目转换为 HarmonyOS（全流程）
  reset              - 重置所有智能体的对话历史
  chat <message>     - 向主智能体发送自由消息
  quit / exit        - 退出程序
=============================================================
```

## 通信模型

- **主 → 子**：主智能体通过 `send_message` 工具向子智能体发送任务，由编排器的 `_dispatch` 函数路由执行
- **子 → 主**：子智能体执行完成后返回结果文本（同步阻塞），结果作为 `send_message` 的工具返回值注入主智能体对话
- **对话隔离**：每个智能体拥有完全独立的 `Conversation` 实例，互不影响
- **单向通信**：子智能体没有 `send_message` 工具，只能响应主智能体的调度

## 项目结构

```
Android2HarmonyAgent/
├── main.py
├── README.md
├── config/
│   ├── __init__.py
│   ├── model_config.py
│   └── agent_config.py
├── core/
│   ├── __init__.py
│   ├── conversation.py
│   └── tools.py
├── utils/
│   ├── __init__.py
│   └── streaming.py
├── agents/
│   ├── __init__.py
│   ├── base_agent.py
│   ├── code_comprehension.py
│   ├── code_generation.py
│   ├── code_test.py
│   └── orchestrator.py
└── examples/
    └── landing/
        └── ...
```
