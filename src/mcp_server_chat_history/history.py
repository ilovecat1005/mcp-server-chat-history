# mcp-server-chat-history — 解析與搜尋邏輯（純 Python，不含 MCP 協定層）

import hashlib
import json
import re
import unicodedata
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
            if not conv.get("id"):
                seed = f"{conv['title']}|{conv.get('created_at')}|{conv['messages'][0]['text'][:80]}"
                conv["id"] = "conv-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
            convs.append(conv)
    convs.sort(key=lambda c: c.get("created_at") or 0)
    return convs


def _chatgpt_branch_nodes(conv):
    mapping = conv.get("mapping") or {}
    if not mapping:
        return []
    if not any((node or {}).get("parent") or (node or {}).get("children")
               for node in mapping.values()):
        # 舊格式沒有樹結構，全部節點依時間排序
        nodes = list(mapping.values())
        nodes.sort(key=lambda n: ((n or {}).get("message") or {}).get("create_time") or 0)
        return nodes
    current = conv.get("current_node")
    if current not in mapping:
        # 沒有 current_node 時，用最新訊息的末端節點
        leaves = [nid for nid, node in mapping.items()
                  if not (node or {}).get("children")]
        def leaf_time(nid):
            m = (mapping[nid] or {}).get("message") or {}
            return m.get("create_time") or 0
        current = max(leaves, key=leaf_time) if leaves else None
    chain = []
    seen = set()
    while current and current in mapping and current not in seen:
        seen.add(current)
        chain.append(mapping[current])
        current = (mapping[current] or {}).get("parent")
    chain.reverse()
    return chain


def _parse_chatgpt(conv):
    messages = []
    for node in _chatgpt_branch_nodes(conv):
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
    return {"id": conv.get("id") or conv.get("conversation_id"),
            "title": (conv.get("title") or "").strip() or "未命名對話",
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
    return {"id": conv.get("uuid") or conv.get("id"),
            "title": (conv.get("name") or "").strip() or "未命名對話",
            "created_at": _ts_to_ms(conv.get("created_at")), "messages": messages}


def _normalize(text):
    """NFKC 正規化並忽略大小寫，回傳 (正規化文字, 每字對應原文索引)。"""
    out = []
    index_map = []
    for i, ch in enumerate(text):
        normalized = unicodedata.normalize("NFKC", ch).lower()
        for c in normalized:
            out.append(c)
            index_map.append(i)
    return "".join(out), index_map


def search(convs, query, only_my_messages=False, limit=20):
    """全文搜尋（新到舊），回傳 [{id, title, created_at, hits: [{role, ts, snippet, count}]}]。"""
    q = unicodedata.normalize("NFKC", query.strip()).lower()
    if not q:
        return []
    radius = 60
    results = []
    for conv in sorted(convs, key=lambda c: c.get("created_at") or 0, reverse=True):
        hits = []
        for msg in conv["messages"]:
            if only_my_messages and msg["role"] != "user":
                continue
            normalized, index_map = _normalize(msg["text"])
            count = normalized.count(q)
            if count == 0:
                continue
            idx = normalized.find(q)
            orig_start = index_map[idx]
            orig_end = index_map[idx + len(q) - 1] + 1
            start = max(0, orig_start - radius)
            end = min(len(msg["text"]), orig_end + radius)
            snippet = ("…" if start > 0 else "") + msg["text"][start:end] + ("…" if end < len(msg["text"]) else "")
            hits.append({"role": msg["role"], "ts": msg["ts"], "snippet": snippet, "count": count})
            if len(hits) >= 5:
                break
        if hits:
            results.append({"id": conv.get("id"), "title": conv["title"],
                            "created_at": conv["created_at"], "hits": hits})
        if len(results) >= limit:
            break
    return results


def find_conversations(convs, title_or_id):
    """先用 id 精確比對，找不到再用標題子字串比對。"""
    exact = [c for c in convs if c.get("id") == title_or_id]
    if exact:
        return exact
    needle = unicodedata.normalize("NFKC", title_or_id).lower()
    return [c for c in convs
            if needle in unicodedata.normalize("NFKC", c["title"]).lower()]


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
    for conv in list(reversed(convs[-limit:])):
        date = ""
        if conv.get("created_at"):
            date = datetime.fromtimestamp(conv["created_at"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        out.append(f"- {conv['title']}（{date}，{len(conv['messages'])} 則訊息，id: {conv.get('id')}）")
    return "\n".join(out)
