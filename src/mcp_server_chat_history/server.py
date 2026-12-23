# mcp-server-chat-history — MCP 協定層：三個工具，全部只讀。

import argparse
import os

from mcp.server.mcpserver import MCPServer

from . import history

mcp = MCPServer("chat-history")
_state = {"convs": [], "source": ""}


def _fmt_date(ms):
    if not ms:
        return "未知時間"
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


@mcp.tool()
def search_history(query: str, only_my_messages: bool = False, limit: int = 20) -> str:
    """全文搜尋使用者過去與 AI 的所有對話。query 為關鍵字；only_my_messages=True 時只搜尋使用者本人送出的訊息。"""
    results = history.search(_state["convs"], query, only_my_messages=only_my_messages, limit=limit)
    if not results:
        return f"沒有找到包含「{query}」的對話。"
    lines = [f"搜尋「{query}」命中 {len(results)} 場對話：", ""]
    for r in results:
        lines.append(f"## {r['title']}（{_fmt_date(r['created_at'])}，id: {r.get('id')}）")
        for h in r["hits"]:
            who = "我" if h["role"] == "user" else "AI"
            lines.append(f"- [{who}，符合 {h.get('count', 1)} 次] {h['snippet']}")
        lines.append("")
    lines.append("用 read_conversation(id 或標題) 可以讀出完整對話。")
    return "\n".join(lines)


@mcp.tool()
def list_conversations(limit: int = 50) -> str:
    """列出最近的對話標題、日期與訊息數。"""
    convs = _state["convs"]
    return f"共 {len(convs)} 場對話，最近 {min(limit, len(convs))} 場：\n\n" + history.list_summaries(convs, limit=limit)


@mcp.tool()
def read_conversation(title: str) -> str:
    """依 id 或標題（可用部分字串比對）讀出一場對話的完整內容。"""
    matches = history.find_conversations(_state["convs"], title)
    if not matches:
        return f"找不到 id 或標題包含「{title}」的對話。可用 list_conversations 先看有哪些。"
    if len(matches) > 1:
        names = "、".join(f"「{c['title']}」（id: {c.get('id')}）" for c in matches[:5])
        return f"有 {len(matches)} 場對話符合，請用 id 指定要讀哪一場：{names}"
    return history.conversation_text(matches[0])


def main():
    parser = argparse.ArgumentParser(description="把 ChatGPT / Claude 匯出檔變成可搜尋的 MCP server")
    parser.add_argument("--file", default=os.environ.get("CHAT_HISTORY_FILE", ""),
                        help="conversations.json 路徑（或設環境變數 CHAT_HISTORY_FILE）")
    args = parser.parse_args()
    if not args.file:
        parser.error("請用 --file 指定 conversations.json 路徑，或設環境變數 CHAT_HISTORY_FILE")
    _state["source"] = args.file
    _fmt, _state["convs"] = history.load(args.file)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
