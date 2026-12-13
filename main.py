import asyncio
import re
import tempfile
import time
from collections import Counter, OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Image
from astrbot.api.star import Context, Star
from astrbot.core.star.filter.command import GreedyStr

from . import links, professional
from .engine import comment, examine, route
from .group_context import collect
from .media import Notice, get_material
from .report import card, describe
from .settings import options

FLAGS = re.compile(
    r"^(仅原文|快速|标准|深度|正经|认真|娱乐|详细|简洁|简短|简版|简介|不点评|不要点评|不鱼评|不要鱼评|别整活)(?:[\s，,:：]+|$)"
)
HELP = "引用要鉴定的消息后发 /今日鉴定，或用 /今日鉴定 正经 详细 文字内容。可选快速、标准、深度，引用群聊文字时可加“仅原文”跳过上下文。分享链接可指定画面、音轨、配图、文案或综合。"


def target(parts, request, tool=False):
    quote = next((p for p in parts if type(p).__name__ == "Reply"), None)
    source = (quote.chain or []) if quote else parts
    attachments = [
        p for p in source if type(p).__name__ in ("Image", "Record", "Video", "File")
    ]
    if len(attachments) > 1:
        raise Notice("一次请只鉴定一个附件。")
    if quote or attachments:
        txt = "".join(
            str(p.text) for p in source if type(p).__name__ == "Plain"
        ).strip()
        if quote and not txt:
            txt = (
                getattr(quote, "message_str", "") or getattr(quote, "text", "") or ""
            ).strip()
        if not txt and not attachments:
            raise Notice("没有读到被引用的素材，请直接发送原件。")
        if (
            attachments
            and getattr(attachments[0], "url", None) is None
            and not getattr(attachments[0], "file", None)
        ):
            raise Notice("请直接发送带原始链接的附件。")
        if not quote and attachments and not tool:
            # Flags are instructions, never evidence about a picture.
            return request, "", attachments[0]
        return request, txt, attachments[0] if attachments else None
    if tool:
        matches = links.urls(request)
        if len(matches) > 1:
            raise Notice("请一次只发一个分享链接。")
        if matches:
            return request.replace(matches[0], " "), matches[0], None
        if not re.search(r"[:：\n]", request):
            raise Notice("请引用消息，或在冒号后附上送检文字。")
        intent, txt = re.split("[:：\n]", request, maxsplit=1)
        return intent, txt.strip(), None
    txt = request.strip()
    flags = []
    while match := FLAGS.match(txt):
        flags.append(match[1])
        txt = txt[match.end() :].strip()
    if not txt or txt in ["帮助", "help"]:
        raise Notice(HELP)
    return " ".join(flags), txt, None


def image_order(text):
    """Positive positions count from the start, negative from the end."""
    text = re.sub(r"\s+", "", text)
    marks = re.findall(
        r"((?:倒数|倒)?第)([零〇一二两三四五六七八九十百\d]+)(?:个|张|幅|份)?", text
    )
    if len(marks) > 1 or re.search(
        r"几张|全部|所有|这[两三四五]张|上次的第|第[^，。！？]{0,8}[和、及与]", text
    ):
        return 0
    if marks:
        prefix, digits = marks[0]
        cn = dict(zip("一二三四五六七八九十两", [*range(1, 11), 2]))
        n = (
            int(digits)
            if digits.isdecimal() and len(digits) <= 3
            else cn.get(digits, 0)
        )
        return -n if prefix.startswith("倒") else n
    if re.search(r"倒数第|第", text):
        return 0
    if re.search(r"最早|开头那张|最开始", text):
        return 1
    if re.search(r"上上张|再上一张|前一张", text):
        return -2
    return None


def context_image(rows, message_id, sender, group, request="", minutes=30):
    # Anchor to the request; later messages must not change what it referred to.
    anchors = [i for i, m in enumerate(rows) if str(m.get("message_id")) == message_id]
    if len(anchors) != 1:
        return None
    i = anchors[0]
    when = int(rows[i]["time"])
    if any(int(a["time"]) > int(b["time"]) for a, b in zip(rows, rows[1:])):
        return None
    order = image_order(request)
    if order == 0:
        return None
    images = []
    for row in reversed(rows[:i]):
        if when - int(row["time"]) > minutes * 60:
            break
        if group:
            if str(row.get("group_id")) != group:
                return None
        elif row.get("message_type") != "private":
            return None
        parts = row.get("message") or []
        if not isinstance(parts, list):
            return None
        batch = [p["data"] for p in parts if p.get("type") == "image"]
        if not batch:
            continue
        if str(row.get("user_id")) != sender:
            if group and not re.search(r"我.{0,4}发", request):
                return None
            continue
        if order is None and len(batch) != 1:
            return None
        images[0:0] = batch
        if order is None:
            break
    if not images or (order and abs(order) > len(images)):
        return None
    index = -1 if order is None else order - 1 if order > 0 else order
    url = images[index].get("url", "")
    if url.startswith(("https://", "http://")):
        return Image(file=url, url=url)
    return None


async def resolve_target(event, request, tool, enabled, minutes=30):
    parts = event.get_messages()
    if (
        not tool
        or not enabled
        or any(
            type(p).__name__ in ("Reply", "Image", "Video", "Record", "File")
            for p in parts
        )
        or re.search(r"https?://", request)
        or not re.search(
            r"(?:这|刚才|刚发|上一|上上|上面|前面|最近|最后|我发|第|前一)[^。！？\n]{0,14}(?:图|照片|截图|相片|画作|张)",
            request,
        )
    ):
        return target(parts, request, tool)
    try:
        if event.get_platform_name() == "aiocqhttp":
            sender = str(event.get_sender_id())
            group = "" if event.is_private_chat() else str(event.get_group_id() or "")
            if not group and not event.is_private_chat():
                raise Notice("请引用要鉴定的图片。")
            op = "get_group_msg_history" if group else "get_friend_msg_history"
            args = {"group_id": int(group)} if group else {"user_id": int(sender)}
            async with asyncio.timeout(5):
                history = await event.bot.call_action(
                    action=op, count=50, self_id=int(event.get_self_id()), **args
                )
            img = context_image(
                history["messages"],
                str(event.message_obj.message_id),
                sender,
                group,
                request,
                minutes,
            )
            if img is not None:
                return request, "", img
    except Exception as exc:
        logger.debug("今日鉴定 上下文图片不可用 %s", type(exc).__name__)
    raise Notice("没能确定你指的是哪张图，请直接引用原图，或注明“我发的第几张图”。")


class TodayDetect(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.cfg = options(config)
        self.raw_config = config
        self.credential_notes = {}
        self.stats = Counter()
        self.pending = set()
        self.active = 0
        self.room = asyncio.Condition()
        self.closed = False
        if hasattr(context, "register_web_api"):
            from .studio import Studio

            self.studio = Studio(self)
            context.register_web_api(
                "/astrbot_plugin_today_detect/studio",
                self.studio.api,
                ["POST"],
                "今日鉴定工作台",
            )
        self.recent = OrderedDict()
        self.last = OrderedDict()

    async def initialize(self):
        self.credential_notes = await professional.import_native(self.raw_config)
        for service, note in self.credential_notes.items():
            logger.warning(f"今日鉴定 · {service} · {note}")

    async def terminate(self):
        async with self.room:
            self.closed = True
            self.room.notify_all()

    @asynccontextmanager
    async def slot(self, uid, c):
        if uid in self.pending:
            raise Notice("你的鉴定正在处理中，请勿重复提交。")
        remaining = c["cooldown"] - (time.monotonic() - self.last.get(uid, -1e8))
        if remaining > 0:
            raise Notice(f"请 {int(remaining) + 1} 秒后再试。")
        if len(self.pending) >= c["parallel"] + c["queue"]:
            raise Notice("鉴定台已满，请稍后再试。")
        self.pending.add(uid)
        started = False
        try:
            try:
                async with asyncio.timeout(c["wait"]), self.room:
                    await self.room.wait_for(
                        lambda: self.closed or self.active < self.cfg["parallel"]
                    )
                    if self.closed:
                        raise Notice("鉴定台正在重载，请稍后再试。")
                    self.active += 1
                    started = True
            except TimeoutError:
                raise Notice("本次排队超时，尚未送检。")
            yield
        finally:
            async with self.room:
                self.pending.discard(uid)
                if started:
                    self.active -= 1
                self.room.notify_all()

    async def run_one(self, event, request, tool=False):
        c = self.cfg
        try:
            card_url = links.card_link(self.context, event, c)
            if card_url:
                instr, txt, part = request, card_url, None
            else:
                instr, txt, part = await resolve_target(
                    event, request, tool, c["recent_image"], c["recent_minutes"]
                )
            candidates = links.urls(txt) if part is None else []
            quoted = any(type(x).__name__ == "Reply" for x in event.get_messages())
            url = ""
            if candidates and (
                tool
                or quoted
                or card_url
                or txt.strip() == candidates[0]
                or links.platform(candidates[0])
                or re.match(
                    r"^(?:画面|视频|音轨|配音|文案|正文|图片|配图|封面|综合|第.{1,3}张)",
                    txt,
                )
            ):
                if len(candidates) > 1:
                    raise Notice("请一次只发一个分享链接。")
                url = candidates[0]
                if not quoted and not card_url and not tool:
                    instr += " " + txt.replace(url, " ")
            opt = route(instr, c)
            scope = event.unified_msg_origin
            uid = (scope, event.get_sender_id())
            async with self.slot(uid, c), asyncio.timeout(c["timeout"]) as budget:
                with tempfile.TemporaryDirectory(prefix="today-detect-") as work:
                    if url:
                        try:
                            m = await links.resolve(
                                self.context,
                                event,
                                url,
                                instr,
                                image_order(instr),
                                c,
                                Path(work),
                                opt["tier"],
                            )
                        except Exception:
                            self.stats["link_failed"] += 1
                            raise
                        opt["share"] = m.note.startswith("多平台解析")
                        self.stats[
                            "link_parser" if opt["share"] else "link_builtin"
                        ] += 1
                    else:
                        m = await get_material(txt, part, Path(work), c, opt["tier"])
                    try:
                        main = await self.context.get_current_chat_provider_id(scope)
                    except Exception:
                        main = ""
                    # Let an initial assessment survive a slow optional review.
                    deadline = budget.when()
                    turns, coverage = await collect(event, instr, txt, part, m, opt, c)
                    r = await examine(
                        self.context,
                        c,
                        m,
                        {**opt, "deadline": deadline, "group_turns": turns},
                        main,
                    )
                    if coverage:
                        r["context_note"] = coverage
                        if turns:
                            self.stats["context_used"] += 1
                        elif coverage != "仅原文":
                            self.stats["context_fallback"] += 1
                    self.last[uid] = time.monotonic()
                    self.last.move_to_end(uid)
                    if len(self.last) > 1024:
                        self.last.popitem(last=False)
                    history = self.recent.get(scope, []) if c["avoid"] else []
                    try:
                        review = await asyncio.wait_for(
                            comment(self.context, c, m, opt, main, event, r, history),
                            min(
                                c["comment_timeout"],
                                max(
                                    0, deadline - asyncio.get_running_loop().time() - 2
                                ),
                            ),
                        )
                        if review and c["avoid"]:
                            self.recent[scope] = (history + [review])[-5:]
                            self.recent.move_to_end(scope)
                            if len(self.recent) > 128:
                                self.recent.popitem(last=False)
                    except Exception as exc:
                        logger.warning("今日鉴定 点评未生成 %s", type(exc).__name__)
                        review = ""
                    label = c["label"][:8] or "点评"
                    embedded = "" if c["separate"] else review
                    text = describe(m, opt, r, embedded, label)
                    pic = None
                    if c["picture"]:
                        try:
                            pic = await asyncio.to_thread(
                                card, m, opt, r, embedded, label
                            )
                        except Exception as exc:
                            logger.warning("今日鉴定 改用文字 %s", type(exc).__name__)
                    result = [
                        (
                            event.chain_result([Image.fromBytes(pic)])
                            if pic
                            else event.plain_result(text)
                        )
                    ]
                    if review and c["separate"]:
                        result.append(event.plain_result(label + "　" + review))
                    if r.get("professional"):
                        self.stats[
                            "expert_ok" if r.get("expert_ok") else "expert_skip"
                        ] += 1
                    self.stats["ok"] += 1
                    self.stats[opt["tier"]] += 1
                    self.stats["review_failed"] += int(bool(r.get("review_failed")))
                    return result
        except Notice as exc:
            self.stats["notice"] += 1
            return [event.plain_result(str(exc))]
        except TimeoutError:
            self.stats["timeout"] += 1
            return [event.plain_result("本次鉴定超时，未生成完整报告。")]
        except Exception as exc:
            self.stats["error"] += 1
            logger.warning("今日鉴定 任务未完成 %s", type(exc).__name__)
            return [
                event.plain_result(
                    "未完成鉴定，请检查素材格式、访问权限和模型输入能力。"
                )
            ]

    # GreedyStr consumes all remaining words, including zero. A default hides this marker in AstrBot.
    @filter.command("今日鉴定")
    async def detect(self, event: AstrMessageEvent, request: GreedyStr):
        """鉴定引用、附件、网页或文字，可选娱乐或正经，快速、标准或深度。"""
        event.stop_event()
        for result in await self.run_one(event, request):
            yield result

    @filter.llm_tool(name="today_detect")
    async def today_detect(self, event: AstrMessageEvent) -> str | None:
        """仅在用户明确要求鉴定 AI 来源或人机味时调用一次，引用群聊文字可参考附近对话，用户要求仅原文时跳过上下文。自动读取当前附件、引用消息、明确指代的近期图片、公开链接或冒号后原文。用户要鉴定平台分享时直接使用本工具，按用户指定分析画面、音轨、配图、文案或综合，不需要先调用其他阅读工具。用户说“鉴定一下这个图片是AI吗”时直接调用，不要求先引用。不要用于普通聊天或猜测群友身份。"""
        msg = event.get_message_str()
        if not self.cfg["tools"] or not re.search(
            r"鉴定|检测|人机味|AI味|是不是.{0,6}AI|(?:图片?|照片|画作).{0,6}是AI|AI率|硅基成分|是不是.{0,5}合成",
            msg,
            re.I,
        ):
            return "未启用或没有明确的鉴定请求。"
        if event.get_extra("today_detect_sent", False):
            return None
        event.set_extra("today_detect_sent", True)
        for result in await self.run_one(event, msg, True):
            await event.send(result)
        # AstrBot treats None as a direct response and closes the tool loop.
        return None
