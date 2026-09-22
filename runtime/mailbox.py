"""Cross-agent message envelopes and version-complete signals."""

import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

# "V1.0 development complete" / "V1.0 repair limit reached, skip"
_SIGNAL_RE = re.compile(
    r"(V[\d.]+)\s*(?:development complete|repair limit reached|版本开发(?:完毕|完成)|达修复上限)"
)


def new_message_id() -> str:
    return uuid.uuid4().hex[:12]


def parse_version_signal(text: str) -> Optional[tuple[str, str]]:
    """Return (version, 'completed'|'skipped') if text contains a version signal."""
    if not text:
        return None
    m = _SIGNAL_RE.search(text)
    if not m:
        return None
    version = m.group(1)
    status = "skipped" if ("repair limit" in m.group(0) or "达修复上限" in m.group(0)) else "completed"
    return version, status


@dataclass
class AgentMessage:
    id: str
    from_agent: str
    to_agent: str
    kind: str  # task | review | result | signal
    prompt: str
    artifacts: list = field(default_factory=list)
    parent_span_id: str = ""

    def is_signal(self) -> bool:
        return self.kind == "signal" or parse_version_signal(self.prompt) is not None
