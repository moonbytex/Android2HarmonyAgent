"""JSONL 对话持久化/恢复（规划 §10.2）。"""

import json
from pathlib import Path


def archive_conversation_file(old_path, new_path) -> bool:
    """归档（重命名）对话 JSONL 文件到目标路径，返回是否成功。"""
    old_path = Path(old_path)
    new_path = Path(new_path)
    try:
        if old_path.exists():
            old_path.rename(new_path)
            print(f"\n  [Archived conversation to {new_path.name}]")
            return True
    except Exception as e:
        print(f"\n  [Warning] Failed to archive conversation file: {e}")
    return False


def load_conversation_from_jsonl(agent, jsonl_path) -> bool:
    """从 JSONL 文件恢复智能体对话历史（断点续跑，规划 §9）。"""
    jsonl_path = Path(jsonl_path)
    if not jsonl_path.exists():
        return False
    conv = agent.conversation
    try:
        seen_system = False
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                role = entry.get("role")
                content = entry.get("content")
                if role == "system":
                    if not seen_system:
                        # 只采纳第一条 system 条目的提示词；
                        # 构造函数已设置则保持不变
                        if not conv.system_prompt:
                            conv.system_prompt = content or ""
                        seen_system = True
                    # system 消息不进 conv.messages，
                    # 由 to_api_messages() 通过 system_prompt 统一处理
                elif role == "user":
                    conv.add_message("user", content or "")
                elif role == "assistant":
                    msg = {
                        "role": "assistant",
                        "content": content,
                        "tool_calls": entry.get("tool_calls"),
                    }
                    reasoning_content = entry.get("reasoning_content")
                    if reasoning_content:
                        msg["reasoning_content"] = reasoning_content
                    conv.messages.append(msg)
                elif role == "tool":
                    conv.add_tool_result(entry.get("tool_call_id", ""), content or "")
        # 标记系统提示词已记录，避免后续 dispatch 时重复写入
        if seen_system:
            agent._system_logged = True
        print(f"[Loaded conversation from {jsonl_path}]")
        return True
    except Exception as e:
        print(f"[Warning] Failed to load conversation from {jsonl_path}: {e}")
        return False


def last_assistant_text(jsonl_path) -> str:
    """读取 JSONL 文件中最后一条非空 assistant 消息的内容（用于完成信号检测）。"""
    jsonl_path = Path(jsonl_path)
    if not jsonl_path.exists():
        return ""
    last_text = ""
    try:
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                content = entry.get("content")
                if entry.get("role") == "assistant" and isinstance(content, str) and content.strip():
                    last_text = content
    except OSError:
        return ""
    return last_text


def jsonl_has_completion_signal(jsonl_path, version: str) -> bool:
    """判断归档对话的最后一条 assistant 消息是否含版本完成/达修复上限信号。"""
    text = last_assistant_text(jsonl_path)
    return (
        f"{version} development complete" in text
        or f"{version} repair limit reached" in text
        or f"{version} 版本开发完成" in text
        or f"{version} 版本开发完毕" in text
        or f"{version} 达修复上限" in text
    )
