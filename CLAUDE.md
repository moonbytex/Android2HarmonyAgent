# Android-to-HarmonyOS Multi-Agent Conversion System

## 项目概述
一个将安卓项目转为鸿蒙项目的多智能体系统，分为代码理解智能体、代码生成智能体和代码测试智能体。

## 智能体架构
- **代码理解智能体** (`agents/code_comprehension.py`): 分析安卓项目，生成功能文档到 `FuncSpec/` 目录
- **代码生成智能体** (`agents/code_generation.py`): 阅读文档，在已初始化的鸿蒙项目中迁移资源并生成代码，可调度测试智能体
- **代码测试智能体** (`agents/code_test.py`): 与鸿蒙模拟器交互，通过 `hdc` 工具安装/启动/截图/点击来验证功能

## 核心文件
| 文件 | 职责 |
|------|------|
| `main.py` | 入口，交互式 CLI，orchestrator 初始化 |
| `agents/orchestrator.py` | 智能体生命周期管理，智能体间通信 |
| `agents/base_agent.py` | 基础智能体类，工具调用循环，流式输出 |
| `core/conversation.py` | 对话管理（Conversation + ConversationManager） |
| `core/tools.py` | 内置工具定义（read/write/glob/grep/edit/bash） |
| `utils/streaming.py` | OpenAI 兼容 API 流式响应 |
| `config/agent_config.py` | 三个智能体的系统提示词 |
| `config/model_config.py` | 模型配置与 OpenAI client 创建 |

## 代码测试智能体常用 hdc 命令
| 操作 | 命令 |
|------|------|
| 安装 HAP | `hdc install <path>` |
| 卸载应用 | `hdc shell bm uninstall -n <bundleName>` |
| 启动应用 | `hdc shell aa start -a EntryAbility -b <bundleName>` |
| 截图 | `hdc shell uitest screenCap -p /data/local/tmp/1.png` |
| 拉取文件 | `hdc file recv /data/local/tmp/1.png ./images/` |
| 单击 | `hdc shell uitest uiInput click <x> <y>` |
| 双击 | `hdc shell uitest uiInput doubleClick <x> <y>` |
| 长按 | `hdc shell uitest uiInput longClick <x> <y>` |
| 输入文本 | `hdc shell uitest uiInput inputText <x> <y> <text>` |
| 返回主页 | `hdc shell uitest uiInput keyEvent Home` |
| 返回 | `hdc shell uitest uiInput keyEvent Back` |
| 搜索控件 | `bash: python search_component.py "<text>"` |

## 坐标系统
模拟器坐标系以左上角为原点，向右为 x 轴正方向，向下为 y 轴正方向。

## HAP 包与 bundleName
- HAP 包一般存放于鸿蒙项目目录 `entry\build\default\outputs\default\` 下
- bundleName 一般存放于鸿蒙项目目录 `AppScope/app.json5` 中
