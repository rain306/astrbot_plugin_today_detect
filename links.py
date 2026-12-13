"""Read one requested share through an optional, already loaded parser."""

import asyncio
import base64
import re
from importlib import import_module
from pathlib import Path
from urllib.parse import urlsplit

from . import media
from .media import Notice

PLUGIN = "astrbot_plugin_multi_parser"
URL = re.compile(r"https?://[^\s，。！？、；<>「」【】]+", re.I)
# Only route actual platform domains. A URL containing another site's BV ID,
# for example, must not be handed to that site's parser.
DOMAINS = {
    "bilibili": "bilibili.com b23.tv bili2233.cn",
    "douyin": "douyin.com iesdouyin.com",
    "redbook": "xiaohongshu.com xhslink.com",
    "weibo": "weibo.com weibo.cn",
    "zhihu": "zhihu.com zhihu.link",
    "tieba": "tieba.baidu.com tieba.com",
    "wechat": "mp.weixin.qq.com channels.weixin.qq.com",
    "pixiv": "pixiv.net",
    "fanqie": "fanqienovel.com fanqie.com",
    "xiaoheihe": "xiaoheihe.cn heybox.cn",
    "qqchannel": "pd.qq.com qun.qq.com",
    "qzone": "qzone.qq.com",
    "github": "github.com",
    "taobao": "taobao.com tmall.com tb.cn",
    "jd": "jd.com 3.cn",
    "pinduoduo": "pinduoduo.com yangkeduo.com",
}


def platform(url):
    try:
        u = urlsplit(url)
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username is not None
            or u.port not in (None, 80, 443)
            or "\\" in url
            or len(url) > 4096
        ):
            raise Notice("请发送普通的公开分享链接。")
    except ValueError:
        raise Notice("无法识别这个链接。") from None
    host = u.hostname.lower().rstrip(".")
    return next(
        (
            key
            for key, names in DOMAINS.items()
            if any(host == d or host.endswith("." + d) for d in names.split())
        ),
        "",
    )


def urls(text):
    return list(dict.fromkeys(x.rstrip(".,;!)]}）”") for x in URL.findall(text)))


def registered(ctx):
    getter = getattr(ctx, "get_registered_star", None)
    slot = getter(PLUGIN) if callable(getter) else None
    if not slot or not getattr(slot, "activated", False):
        return None
    return getattr(slot, "star_cls", None)


def status(ctx, c):
    if not c["allow_web"]:
        return "链接读取已关闭"
    if not c["use_multi_parser"]:
        return "已关闭 · 内置读取"
    try:
        plugin = registered(ctx)
        if not plugin:
            return "未启用 · 内置读取"
        if not callable(getattr(plugin, "_access_for_event", None)):
            return "接口不兼容"
        return f"已连接 · 启用 {len(list(plugin.enabled_parsers()))} 个平台"
    except Exception:
        return "暂不可用"


def card_link(ctx, event, c):
    """Read a QQ JSON card, never a thumbnail or a guessed link."""
    parts = event.get_messages()
    reply = next((x for x in parts if type(x).__name__ == "Reply"), None)
    segments = (reply.chain or []) if reply else parts
    cards = [x for x in segments if type(x).__name__ == "Json"]
    if not cards or any(
        type(x).__name__ in ("Image", "Record", "Video", "File") for x in segments
    ):
        return ""
    if not c["allow_web"] or not c["use_multi_parser"]:
        raise Notice("分享卡片需要启用链接读取和多平台解析，请改发原件。")
    try:
        plugin = registered(ctx)
        package = type(plugin).__module__.rsplit(".", 1)[0]
        source = import_module(
            package + ".services.message_context"
        ).context_from_segments(cards)
        links = list(dict.fromkeys(source.json_urls))
    except Exception:
        raise Notice("未能读取分享卡片，请发送一条完整链接。") from None
    if len(links) != 1 or not platform(links[0]):
        raise Notice("请一次只发送一条可识别的平台分享链接。")
    return links[0]


def intent(s, default):
    for pattern, mode in [
        ("综合|整体鉴定|整体分析", "综合"),
        ("封面", "封面"),
        ("配音|音轨|人声|音频|声音|旁白", "音轨"),
        ("文案|文字|简介|正文|文章", "文案"),
        (r"配图|图片|第[一二两三四五六七八九十\d]+张|这张图", "配图"),
        ("画面|视频", "画面"),
    ]:
        if re.search(pattern, s):
            return mode
    return default


def body_of(content):
    # Parser extra_lines include statistics, error notices and transport details.
    chunks = [
        content.description,
        *[i.value for i in content.ordered_contents if i.kind == "text"],
    ]
    return "\n".join(dict.fromkeys(x.strip() for x in chunks if x and x.strip()))


def picture_bytes(ref, result, registry, limit):
    if ref.startswith(("base64://", "data:image/")):
        encoded = ref[9:] if ref.startswith("base64://") else ref.partition(",")[2]
        if len(encoded) > limit * 1.4:
            raise Notice("分享配图超过大小限制。")
        data = base64.b64decode(encoded, validate=True)
    else:
        # Never open an arbitrary path specified in a message or in a URL.
        if not ref or ref not in {str(f) for f in registry.paths(result)}:
            raise Notice("解析器没有返回这张配图的原件，请直接发图片。")
        p = Path(ref)
        if p.is_symlink() or not p.is_file() or p.stat().st_size > limit:
            raise Notice("分享配图不可读取或超过大小限制。")
        with p.open("rb") as f:
            data = f.read(limit + 1)
    if not data or len(data) > limit:
        raise Notice("分享配图为空或超过大小限制。")
    return data


async def extract(result, tools, source, mode, index, c, folder, tier, url):
    content = result.content
    bundle = result.media
    slots = result.image_slots
    body = body_of(content)
    link = bundle.video_url
    audio = bundle.audio_url
    limit = c["limit"] * 1024**2
    video_post = bool(
        link
        or bundle.video_download_host_suffixes
        or re.search(r"视频直链|视频地址|视频链接", " ".join(content.extra_lines))
        or (
            source == "bilibili" and re.search(r"/video/|/bangumi/", urlsplit(url).path)
        )
    )
    whole = mode == "综合"
    if whole and tier == "快速":
        raise Notice("综合鉴定请用标准或深度档，快速档一次只检测一种素材。")
    if mode in ("自动", "综合"):
        if video_post:
            mode = "画面"
        elif audio:
            mode = "音轨"
        elif slots and (whole or not body or source in ("pixiv", "redbook", "douyin")):
            mode = "配图"
        else:
            mode = "文案"
    if mode == "文案":
        if not body:
            raise Notice("只取得标题或平台信息，没有可鉴定的正文。")
        m = media.textual(body, c["chars"], "网页")
        m.note = "仅分享文字 · " + m.note
    elif mode in ("配图", "封面"):
        if mode == "封面" and not content.cover_urls:
            raise Notice("这条分享没有提供独立封面。")
        if not slots or index > len(slots):
            raise Notice(f"这条分享可定位 {len(slots)} 张图片，请指定有效序号。")
        if mode == "封面" and slots[0] != content.cover_urls[0]:
            raise Notice("无法确认分享封面，请直接发图。")
        data = await asyncio.to_thread(
            picture_bytes, slots[index - 1], result, tools.TemporaryFileRegistry, limit
        )
        m = await asyncio.to_thread(
            media.parse_file, data, "image", "image/jpeg", c["chars"], folder
        )
        label = "封面" if slots[index - 1] in content.cover_urls else "配图"
        m.note = f"{label} {index}/{len(slots)} · " + m.note
    else:
        ref = (audio or link) if mode == "音轨" else link
        if not ref:
            raise Notice(
                f"未取到可用的{mode}，没有用封面或简介代替。可直接发原件或指定“文案”。"
            )
        suffixes = (
            tuple(bundle.video_download_host_suffixes or ()) if ref == link else ()
        )
        data, name, mime = await media.download(
            ref,
            limit,
            suffixes=suffixes,
            referer="https://www.bilibili.com/" if source == "bilibili" else "",
        )
        path = await asyncio.to_thread(
            media.parse_file, data, name, mime, c["chars"], folder
        )
        if not isinstance(path, Path):
            raise Notice("分享未返回可解码的媒体文件，请直接发送原件。")
        m = await media.audiovisual(
            path,
            min(12, c["frames"] * (2 if tier == "深度" else 1)),
            mode == "音轨",
            c["seconds"],
        )
        if mode == "画面" and m.kind != "视频":
            raise Notice("仅取得音频，未读到视频画面。")
    if whole:
        if m.kind not in ("视频", "图片") or not body:
            raise Notice("综合鉴定需要画面或配图和分享正文，请指定一种已有素材。")
        text = media.textual(body, c["chars"], "网页")
        m.text = text.text
        m.note = (
            m.note.replace("仅抽帧分析画面", "抽帧")
            + f" + 分享文字 {text.note} · 未分析音轨"
        )
    return m


async def read(ctx, event, url, mode, index, c, folder, tier):
    key = platform(url)
    if not key:
        return None
    if not c["allow_web"]:
        raise Notice("链接读取已关闭。")
    plugin = registered(ctx) if c["use_multi_parser"] else None
    if not plugin:
        if mode not in ("自动", "文案") or (
            mode == "自动" and key in ("bilibili", "douyin", "redbook", "pixiv")
        ):
            raise Notice("请启用多平台内容解析，或直接发送要鉴定的媒体文件。")
        return None
    try:
        package = type(plugin).__module__.rsplit(".", 1)[0]
        tools = import_module(package + ".services.parsing.share_tool")
        source = import_module(package + ".core.contracts").ParseContext(text=url)
        access = plugin._access_for_event(event)
        async with asyncio.timeout(c["share_timeout"]):
            with access.feature_scope():
                for parser in access.parsers(plugin.enabled_parsers()):
                    if parser.name != key or not await parser.match(source):
                        continue
                    token = tools.requested_image_number.set(
                        index
                        if mode in ("配图", "封面", "综合", "自动")
                        and not (
                            mode == "自动"
                            and key == "bilibili"
                            and "/video/" in urlsplit(url).path
                        )
                        else 0
                    )
                    try:
                        with tools.TemporaryFileRegistry.capture():
                            result = await parser.parse(source)
                            try:
                                if result.diagnostics.skipped:
                                    continue
                                if result.diagnostics.error:
                                    raise Notice(
                                        "该分享暂时无法读取，请检查平台登录状态，或直接发原件。"
                                    )
                                m = await extract(
                                    result,
                                    tools,
                                    key,
                                    mode,
                                    index,
                                    c,
                                    folder,
                                    tier,
                                    url,
                                )
                                m.note = (
                                    f"多平台解析 · {parser.display_name} · " + m.note
                                )
                                return m
                            finally:
                                tools.cleanup_temporary_files(result)
                    finally:
                        tools.requested_image_number.reset(token)
        raise Notice("本会话未启用该平台或对应内容类型，或链接格式不受支持。")
    except Notice:
        raise
    except TimeoutError:
        raise Notice("分享解析超时，请改发原件或选取短片段。") from None
    except Exception as exc:
        if type(exc).__name__ == "CookieAccessError":
            raise Notice("该平台需要登录，请在多平台内容解析中检查登录状态。") from None
        raise Notice(
            "无法取得分享中的指定素材，请检查解析插件和平台权限，或改发原件。"
        ) from None


async def resolve(ctx, event, url, instr, order, c, folder, tier):
    if not c["allow_web"]:
        raise Notice("链接读取已关闭，请直接发送素材。")
    mode = intent(instr, c["share_default"] if platform(url) else "自动")
    if mode == "配图" and order is not None and order < 1:
        raise Notice("分享配图请从第 1 张开始指定一个正序编号。")
    index = order if mode == "配图" and order else 1
    result = await read(ctx, event, url, mode, index, c, folder, tier)
    if result is not None:
        return result
    if index != 1 or mode in ("综合", "封面"):
        raise Notice("该链接无法定位指定对象，请直接发送原件。")
    m = await media.get_material(url, None, folder, c, tier, force_audio=mode == "音轨")
    expected = {
        "音轨": {"语音"},
        "配图": {"图片"},
        "画面": {"视频"},
        "文案": {"文档", "网页", "代码", "文字"},
    }
    if mode in expected and m.kind not in expected[mode]:
        raise Notice("链接没有返回指定的素材，请直接发送原件。")
    m.note = (
        "内置读取 · 仅网页文字 · " if m.kind == "网页" else "内置读取 · "
    ) + m.note
    return m
