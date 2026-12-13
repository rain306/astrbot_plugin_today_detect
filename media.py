import asyncio
import base64
import io
import ipaddress
import json
import re
import socket
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import aiohttp
from PIL import Image, ImageOps


class Notice(Exception):
    """Safe to display to the requester."""


@dataclass
class Material:
    kind: str
    text: str = ""
    note: str = ""
    pictures: list = field(default_factory=list)
    audio: str = ""
    stamps: list = field(default_factory=list)
    peaks: list = field(default_factory=list)


def public(addr):
    ip = ipaddress.ip_address(addr)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or getattr(ip, "sixtofour", None)
        or getattr(ip, "teredo", None)
    ):
        raise Notice("只支持公开网络上的链接。")


class PublicResolver(aiohttp.abc.AbstractResolver):
    async def resolve(self, host, port=0, family=socket.AF_INET):
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=family, type=socket.SOCK_STREAM
        )
        out = []
        for fam, _, proto, _, sa in infos:
            public(sa[0])
            out.append(
                dict(
                    hostname=host,
                    host=sa[0],
                    port=port,
                    family=fam,
                    proto=proto,
                    flags=socket.AI_NUMERICHOST,
                )
            )
        return out

    async def close(self):
        pass


async def download(url, limit, *, suffixes=(), referer=""):
    from yarl import URL

    async with aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=PublicResolver()),
        timeout=aiohttp.ClientTimeout(total=18),
        trust_env=False,
        auto_decompress=False,
        cookie_jar=aiohttp.DummyCookieJar(),
        headers={
            "Accept-Encoding": "identity",
            **({"Referer": referer} if referer else {}),
        },
    ) as client:
        for _ in range(4):
            u = URL(url)
            if (
                u.scheme not in ("https", "http")
                or u.user is not None
                or not u.raw_host
                or u.port not in (80, 443)
                or "%" in u.raw_host
            ):
                raise Notice("需要普通 HTTP 或 HTTPS 链接。")
            try:
                public(u.raw_host)
            except ValueError:
                if re.fullmatch(r"[0-9.]+", u.raw_host):
                    raise Notice("地址格式有误。")
            if suffixes and not any(
                u.raw_host == d or u.raw_host.endswith("." + d) for d in suffixes
            ):
                raise Notice("媒体地址与平台声明的来源不一致。")
            async with client.get(u, allow_redirects=False) as res:
                if res.status in (301, 302, 303, 307, 308):
                    url = urljoin(str(u), res.headers.get("Location", ""))
                    continue
                if (
                    res.status != 200
                    or res.headers.get("Content-Encoding", "identity") != "identity"
                ):
                    raise Notice("链接未返回可读取的原文，请直接发素材。")
                buf = bytearray()
                async for chunk in res.content.iter_chunked(65536):
                    buf.extend(chunk)
                    if len(buf) > limit:
                        raise Notice("素材超过大小上限。")
                return bytes(buf), u.path, res.content_type
    raise Notice("链接跳转次数过多。")


def textual(s, cap, kind="文字"):
    s = s.strip()
    if not s:
        raise Notice("没有读到正文，请直接发送文字或图片。")
    if kind == "文字" and re.search(
        r"^\s*(?:\x60{3}|def \w+\(|import \w+|function \w+\(|#include|const \w+ ?=)",
        s,
        re.M,
    ):
        kind = "代码"
    note = f"{len(s)} 字"
    if len(s) > cap:
        n = cap // 4
        s = "\n[…]\n".join(
            s[i : i + n] for i in [round((len(s) - n) * j / 3) for j in range(4)]
        )
        note += f" · 四段抽样 {4 * n} 字"
    return Material(kind, s, note)


def parse_file(data, name, mime, cap, folder):
    ext = Path(urlsplit(name).path).suffix.lower()
    if not data:
        raise Notice("素材为空。")
    if (
        data.startswith((b"\x89PNG", b"\xff\xd8", b"GIF8", b"BM"))
        or data[8:12] == b"WEBP"
        or mime.startswith("image/")
    ):
        out = folder / "image.jpg"
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 16000000:
                raise Notice("请将图片缩小到 1600 万像素以内。")
            note = f"{im.format} · {im.width} × {im.height}"
            if getattr(im, "is_animated", False):
                note += " · 仅首帧"
            # Only metadata field names, never EXIF coordinates, owner names or prompt contents.
            if set(im.info) & {"parameters", "workflow", "prompt"}:
                note += " · 含生成工具常见字段，未验真"
            im.thumbnail((1440, 1440))
            ImageOps.exif_transpose(im).convert("RGB").save(out, quality=93)
        return Material("图片", note=note, pictures=[str(out)])
    if data.startswith(b"%PDF"):
        if len(data) > 6 * 1024 * 1024:
            raise Notice("请提交 6 MB 以内的 PDF。")
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Notice("暂不支持加密 PDF。")
        total = len(reader.pages)
        pages = sorted(
            {
                round(i * (total - 1) / min(11, max(1, total - 1)))
                for i in range(min(12, total))
            }
        )
        m = textual(
            "\n".join((reader.pages[i].extract_text() or "")[:20000] for i in pages),
            cap,
            "文档",
        )
        m.note += f" · {len(pages)}/{total} 页"
        return m
    if data.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if (
                "word/document.xml" not in z.namelist()
                or z.getinfo("word/document.xml").file_size > 4000000
            ):
                raise Notice("文档请使用小型 DOCX、PDF 或纯文本。")
            xml = z.read("word/document.xml")
            if b"<!DOCTYPE" in xml.upper():
                raise Notice("文档格式不支持。")
            root = ElementTree.fromstring(xml)
            return textual(
                "\n".join(
                    "".join(t.text or "" for t in p.iter("{*}t"))
                    for p in root.iter("{*}p")
                ),
                cap,
                "文档",
            )
    if (
        mime.startswith(("video/", "audio/"))
        or ext
        in (
            ".silk",
            ".amr",
            ".mp3",
            ".wav",
            ".m4a",
            ".flac",
            ".ogg",
            ".aac",
            ".mp4",
            ".mkv",
            ".mov",
            ".webm",
            ".avi",
        )
        or data[:4] in (b"RIFF", b"OggS", b"fLaC", b"\x1aE\xdf\xa3")
        or data[4:8] == b"ftyp"
    ):
        f = folder / "input.bin"
        f.write_bytes(data)
        return f
    if mime in ("text/html", "application/xhtml+xml") or ext in (".htm", ".html"):
        from bs4 import BeautifulSoup

        doc = BeautifulSoup(data[:1500000], "html.parser")
        for tag in doc(
            ["script", "style", "nav", "header", "footer", "noscript", "form"]
        ):
            tag.decompose()
        node = doc.find("article") or doc.find("main") or doc
        return textual(node.get_text("\n", strip=True), cap, "网页")
    if b"\0" in data or not (
        mime.startswith("text/")
        or ext
        in (
            ".txt",
            ".md",
            ".py",
            ".json",
            ".java",
            ".ts",
            ".c",
            ".cpp",
            ".js",
            ".rs",
            ".go",
            ".csv",
            ".log",
        )
    ):
        raise Notice("暂不支持这个文件格式，请直接发送正文或截图。")
    return textual(
        data.decode("utf-8-sig"),
        cap,
        (
            "代码"
            if ext in (".py", ".java", ".ts", ".c", ".cpp", ".js", ".rs", ".go")
            else "文档"
        ),
    )


async def ff(cmd, *args):
    try:
        p = await asyncio.create_subprocess_exec(
            cmd,
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "mov,matroska,webm,mp3,wav,flac,ogg,aac,amr,avi,mp3,3gp,m4a,3g2,mj2",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise Notice("语音、视频分析需要 FFmpeg 和 ffprobe。")
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 20)
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()
    if p.returncode:
        raise Notice("无法解码媒体，请改发 MP4、WAV 或 MP3 文件。")
    return out


async def audiovisual(f, count, force_audio=False, seconds=45):
    import array
    import math
    import wave

    info = json.loads(
        await ff(
            "ffprobe",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            str(f),
        )
    )
    sec = float(info.get("format", {}).get("duration", 0))
    if not math.isfinite(sec) or sec <= 0 or sec > 900:
        raise Notice("请提供时长可读且不超过 15 分钟的片段。")
    if not force_audio and any(x["codec_type"] == "video" for x in info["streams"]):
        m = Material("视频", note=f"{sec:.1f} 秒 · 仅抽帧分析画面")
        for i in range(count):
            t = round((i + 0.2) * sec / count, 2)
            path = f.parent / f"f{i}.jpg"
            await ff(
                "ffmpeg",
                "-threads",
                "1",
                "-ss",
                str(t),
                "-i",
                str(f),
                "-an",
                "-vf",
                "scale=768:768:force_original_aspect_ratio=decrease",
                "-frames:v",
                "1",
                "-threads",
                "1",
                str(path),
            )
            if path.exists():
                m.pictures.append(str(path))
                m.stamps.append(t)
        if not m.pictures:
            raise Notice("没有读到关键帧。")
        m.note += f" · {len(m.stamps)} 帧"
        return m
    path = f.parent / "audio.wav"
    await ff(
        "ffmpeg",
        "-threads",
        "1",
        "-i",
        str(f),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-t",
        str(seconds),
        str(path),
    )
    with wave.open(str(path)) as wav:
        samples = array.array("h", wav.readframes(16000 * seconds))
    if not samples:
        raise Notice("没有读到音轨。")
    step = max(1, len(samples) // 110)
    peaks = [max(map(abs, samples[i : i + step])) for i in range(0, len(samples), step)]
    return Material(
        "语音",
        note=f"{sec:.1f} 秒 · 分析前 {len(samples) / 16000:.1f} 秒",
        audio=str(path),
        peaks=peaks,
    )


def _normalized_media(path, kind, limit):
    """Only read framework-normalized attachments, never a path from message text."""
    import os
    import stat

    from astrbot.core.utils.astrbot_path import get_astrbot_temp_path

    root = Path(get_astrbot_temp_path()).resolve()
    p = Path(path)
    prefix = {"Image": "media_image_", "Record": "media_audio_"}[kind]
    try:
        if not (
            p.is_absolute()
            and p.name.startswith(prefix)
            and p.parent.resolve() == root
            and not p.is_symlink()
            and p.resolve(strict=True).parent == root
        ):
            raise Notice("附件未保存在 AstrBot 临时目录，请重新发送原件。")
        before = p.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise Notice("附件格式不受支持。")
        if before.st_size > limit:
            raise Notice("素材超过大小上限。")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(p, flags), "rb") as f:
            if not os.path.samestat(before, os.fstat(f.fileno())):
                raise Notice("附件已变化，请重新发送。")
            data = f.read(limit + 1)
    except (ValueError, OSError, RuntimeError):
        raise Notice("临时附件已失效，请重新发送原件。") from None
    if kind == "Record" and not (data[:4] == b"RIFF" and data[8:12] == b"WAVE"):
        raise Notice("语音未转换为 WAV，请重新发送。")
    return data


async def get_material(text, part, folder, c, tier, *, force_audio=False):
    cap = min(20000, max(400, c["chars"]))
    limit = min(40, max(1, c["limit"])) * 1024**2
    audio = force_audio
    if part is None:
        if not re.fullmatch(r"https?://\S+", text.strip(), re.I):
            return textual(text, cap)
        if not c["allow_web"]:
            raise Notice("链接读取已关闭，请粘贴正文。")
        data, name, mime = await download(text.strip(), limit)
    else:
        typ = type(part).__name__
        audio = typ == "Record"
        mime = {"Image": "image/jpeg", "Video": "video/mp4", "Record": "audio/wav"}.get(
            typ, ""
        )
        name = getattr(part, "name", "") or ""
        ref = getattr(part, "url", "") or getattr(part, "file", "") or ""
        path = getattr(part, "path", None)
        if (
            typ in ("Image", "Record")
            and path
            and path == getattr(part, "file", None)
            and (typ == "Record" or path == ref)
            and Path(path).is_absolute()
        ):
            data = await asyncio.to_thread(_normalized_media, path, typ, limit)
        elif ref.startswith("base64://"):
            if len(ref) > limit * 1.4:
                raise Notice("素材超过大小上限。")
            data = base64.b64decode(ref[9:], validate=True)
        elif ref.startswith(("http://", "https://")):
            data, urlname, ctype = await download(ref, limit)
            name = name or urlname
            mime = mime or ctype
        else:
            raise Notice("QQ 没有提供可读取的附件链接，请重新发送原件。")
    if len(data) > limit:
        raise Notice("素材超过大小上限。")
    m = await asyncio.to_thread(parse_file, data, name, mime, cap, folder)
    if isinstance(m, Path):
        if b"#!SILK_V3" in data[:12]:
            import wave

            try:
                import pilk
            except ImportError:
                raise Notice("QQ SILK 语音需要 pilk，也可以发送 WAV 音频。")
            pcm = folder / "voice.pcm"
            await asyncio.to_thread(pilk.decode, str(m), str(pcm), 24000)
            m = folder / "voice.wav"
            with wave.open(str(m), "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", "NONE"))
                wav.writeframes(pcm.read_bytes())
        return await audiovisual(
            m,
            min(12, max(3, c["frames"] * (2 if tier == "深度" else 1))),
            audio,
            c["seconds"],
        )
    return m
