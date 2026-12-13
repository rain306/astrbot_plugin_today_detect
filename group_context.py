"""Bounded, per-request context for a single quoted QQ message."""

import asyncio
import re


def clean_text(s):
    # Limit obvious identifiers in neighbouring messages before calling a model.
    s = re.sub(
        r"\[CQ:[^\]]*\]|https?://\S+|[\w.+-]+@[\w.-]+\.[a-zA-Z]+|@\S+|(?<!\d)\d{5,}(?!\d)",
        " ",
        s,
        flags=re.I,
    )
    s = re.sub(r"[\x00-\x1f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", s)
    return " ".join(s.split())


def text_of(row):
    parts = row.get("message")
    if not isinstance(parts, list):
        return ""
    return "".join(
        str(x["data"].get("text") or "")
        for x in parts
        if isinstance(x, dict)
        and x.get("type") == "text"
        and isinstance(x.get("data"), dict)
    ).strip()


def window(rows, group, author, bot, anchor, request, original, c):
    """Use only a uniquely located quote and request in this exact group."""
    if not isinstance(rows, list) or len(rows) > 100 or not rows:
        return None
    if any(
        not isinstance(x, dict)
        or str(x.get("group_id")) != group
        or x.get("message_type", "group") != "group"
        for x in rows
    ):
        return None
    ids = [str(r.get("message_id") or "") for r in rows]
    if (
        not all(ids)
        or len(set(ids)) != len(rows)
        or anchor not in ids
        or request not in ids
    ):
        return None
    clocks = [int(r["time"]) for r in rows]
    if clocks[0] > clocks[-1]:
        rows = rows[::-1]
        clocks.reverse()
        ids.reverse()
    if clocks[0] <= 0 or clocks != sorted(clocks):
        return None
    a, b = ids.index(anchor), ids.index(request)
    if a >= b or str(rows[a].get("user_id")) != author:
        return None
    if " ".join(text_of(rows[a]).split()) != " ".join(original.split()):
        return None
    limit = c["context_minutes"] * 60
    remaining = c["context_chars"]
    selected = {}
    # Prefer nearest turns on either side, then restore conversation order.
    for offset in range(1, max(c["context_before"], c["context_after"]) + 1):
        for i, allowed in (
            (a - offset, c["context_before"]),
            (a + offset, c["context_after"]),
        ):
            if offset > allowed or not 0 <= i < b or abs(clocks[i] - clocks[a]) > limit:
                continue
            row = rows[i]
            uid = str(row.get("user_id") or "")
            if (
                not uid
                or uid == bot
                or (c["context_scope"] == "只看原作者" and uid != author)
            ):
                continue
            raw = text_of(row)
            if (
                not raw
                or raw.startswith(("/", "!", "！"))
                or re.search(
                    r"今日鉴定|(?:鉴定|检测).{0,12}(?:人机|AI味)|(?:密码|验证码|密钥|token|cookie|secret|sk-|LTAI)",
                    raw,
                    re.I,
                )
            ):
                continue
            text = clean_text(raw)
            if not text or text == clean_text(original) or remaining < 1:
                continue
            clipped = text[: min(remaining, 240)]
            selected[i] = (uid, clipped)
            remaining -= len(clipped)
    aliases = {}
    turns = []
    for i in sorted(selected):
        uid, text = selected[i]
        label = (
            "原作者"
            if uid == author
            else aliases.setdefault(uid, f"群友{len(aliases) + 1}")
        )
        turns.append(dict(位置="前" if i < a else "后", 发言者=label, 内容=text))
    return turns


async def collect(event, request, txt, part, m, opt, c):
    """Return separate evidence and a public coverage label. Never cache rows."""
    if (
        not c["context_enabled"]
        or m.kind != "文字"
        or part is not None
        or opt["tier"] == "快速"
        or (not opt["fun"] and len(re.sub(r"\s", "", m.text)) < c["minimum"])
        or not (c["context_before"] or c["context_after"])
    ):
        return [], ""
    try:
        if event.get_platform_name() != "aiocqhttp" or event.is_private_chat():
            return [], ""
        quotes = [x for x in event.get_messages() if type(x).__name__ == "Reply"]
        if len(quotes) != 1:
            return [], ""
        if re.search(r"仅原文|只看原文|不(?:用|看|读|参考|带)(?:群聊)?上下文", request):
            return [], "仅原文"
        group = str(event.get_group_id() or "")
        author = str(quotes[0].sender_id or "")
        anchor = str(quotes[0].id or "")
        trigger = str(event.message_obj.message_id or "")
        bot = str(event.get_self_id() or "")
        if not all(s and s != "0" for s in (group, author, anchor, trigger, bot)):
            return [], "未定位引用 · 仅原文"
        async with asyncio.timeout(4):
            result = await event.bot.call_action(
                action="get_group_msg_history",
                group_id=int(group),
                count=100,
                self_id=int(bot),
            )
        turns = window(result["messages"], group, author, bot, anchor, trigger, txt, c)
        if turns is None:
            return [], "未定位引用 · 仅原文"
        if not turns:
            return [], "范围内无可用对话 · 仅原文"
        before = sum(x["位置"] == "前" for x in turns)
        return turns, f"群聊语境 · 前 {before} 条 / 后 {len(turns) - before} 条"
    except Exception:
        return [], "群聊记录不可用 · 仅原文"
