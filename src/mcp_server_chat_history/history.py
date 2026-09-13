# mcp-server-chat-history — 解析與搜尋邏輯（純 Python，不含 MCP 協定層）

import json
import re
from datetime import datetime, timezone


def detect_format(data):
    """判斷匯出檔格式：chatgpt / claude / None。"""
    if not isinstance(data, list) or not data:
        return None
    sample = data[:50]
    if any(isinstance(c, dict) and "mapping" in c for c in sample):
        return "chatgpt"
    if any(isinstance(c, dict) and "chat_messages" in c for c in sample):
        return "claude"
    return None


def _ts_to_ms(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value * 1000)
    if isinstance(value, str):
        normalized = re.sub(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\.(\d+)", lambda m: f"{m.group(1)}.{m.group(2)[:3]}", value)
        try:
            return int(datetime.fromisoformat(normalized.replace("Z", "+00:00")).timestamp() * 1000)
        except ValueError:
            return None
    return None


def load(path):
    """讀入 conversations.json，回傳 (格式, 對話列表)。"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    fmt = detect_format(data)
    if fmt is None:
        raise SystemExit("認不出這個格式。請使用 ChatGPT 或 Claude 官方匯出的 conversations.json。")
    return fmt, parse_conversations(data, fmt)


def parse_conversations(data, fmt):
    convs = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        conv = _parse_chatgpt(raw) if fmt == "chatgpt" else _parse_claude(raw)
        if conv and conv["messages"]:
            convs.append(conv)
    convs.sort(key=lambda c: c.get("created_at") or 0)
    return convs


def _parse_chatgpt(conv):
    messages = []
    for node in (conv.get("mapping") or {}).values():
        m = (node or {}).get("message")
        if not m:
            continue
        role = (m.get("author") or {}).get("role")
        if role not in ("user", "assistant"):
            continue
        parts = (m.get("content") or {}).get("parts") or []
        text = "\n".join(p for p in parts if isinstance(p, str)).strip()
        if not text:
            continue
        messages.append({"role": role, "ts": _ts_to_ms(m.get("create_time")), "text": text})
    messages.sort(key=lambda x: x["ts"] or 0)
    return {"title": (conv.get("title") or "").strip() or "未命名對話",
            "created_at": _ts_to_ms(conv.get("create_time")), "messages": messages}


def _parse_claude(conv):
    messages = []
    for m in conv.get("chat_messages") or []:
        role = {"human": "user", "assistant": "assistant"}.get(m.get("sender"))
        if role is None:
            continue
        text = m.get("text") or ""
        if not text.strip():
            content = m.get("content")
            if isinstance(content, list):
                text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
        text = text.strip()
        if not text:
            continue
        messages.append({"role": role, "ts": _ts_to_ms(m.get("created_at")), "text": text})
    return {"title": (conv.get("name") or "").strip() or "未命名對話",
            "created_at": _ts_to_ms(conv.get("created_at")), "messages": messages}


def search(convs, query, only_my_messages=False, limit=20):
    """全文搜尋，回傳 [{title, created_at, hits: [{role, ts, snippet}]}]。"""
    q = query.strip().lower()
    if not q:
        return []
    radius = 60
    results = []
    for conv in convs:
        hits = []
        for msg in conv["messages"]:
            if only_my_messages and msg["role"] != "user":
                continue
            lower = msg["text"].lower()
            idx = lower.find(q)
            if idx == -1:
                continue
            start = max(0, idx - radius)
            end = min(len(msg["text"]), idx + len(q) + radius)
            snippet = ("…" if start > 0 else "") + msg["text"][start:end] + ("…" if end < len(msg["text"]) else "")
            hits.append({"role": msg["role"], "ts": msg["ts"], "snippet": snippet})
            if len(hits) >= 5:
                break
        if hits:
            results.append({"title": conv["title"], "created_at": conv["created_at"], "hits": hits})
        if len(results) >= limit:
            break
    return results


def conversation_text(conv, max_chars=40000):
    """把一場對話排版成可讀文字。"""
    lines = [f"# {conv['title']}", ""]
    for msg in conv["messages"]:
        who = "我" if msg["role"] == "user" else "AI"
        lines.append(f"**{who}：**")
        lines.append(msg["text"])
        lines.append("")
        if sum(len(l) for l in lines) > max_chars:
            lines.append("（內容過長，已截斷）")
            break
    return "\n".join(lines)


def list_summaries(convs, limit=50):
    out = []
    for conv in convs[-limit:]:
        date = ""
        if conv.get("created_at"):
            date = datetime.fromtimestamp(conv["created_at"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        out.append(f"- {conv['title']}（{date}，{len(conv['messages'])} 則訊息）")
    return "\n".join(out)
