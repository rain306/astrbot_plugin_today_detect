"""AstrBot plugin page. Preview uses fixed fixtures and the QQ report renderer."""

import asyncio
import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

from . import professional as pro
from .engine import media_support, route
from .links import status as link_status
from .media import Material
from .report import card, describe, font
from .settings import BOUNDS, FIELDS, options

SAMPLES = {
    "文字": (
        "遇到问题，首先要解决问题。至于怎么解决，还要看具体是什么问题。",
        "有效信息",
        7,
        "转人工难度",
        98,
        "鉴定为人机",
        "把问题又寄回来了，还是到付。",
    ),
    "图片": (
        "杯子与桌面",
        "重力配合度",
        21,
        "悬浮指数",
        95,
        "引力请假",
        "杯子没落地，牛顿先落泪。",
    ),
    "视频": (
        "小球轨迹",
        "轨迹连续性",
        35,
        "瞬移指数",
        81,
        "物理掉帧",
        "进度条没动，它先快进了。",
    ),
    "语音": (
        "合成波形演示",
        "换气频率",
        12,
        "播音腔",
        96,
        "转人工中",
        "没听见换气，听见工号了。",
    ),
    "代码": (
        "def solve(problem):\n    # solve the problem\n    return solve(problem)",
        "注释含金量",
        6,
        "循环热情",
        99,
        "栈先下班",
        "问题没解决，栈先满了。",
    ),
    "文档": (
        "本次会议决定，下周召开会议，讨论下一次会议的具体时间。",
        "会议密度",
        98,
        "决策浓度",
        8,
        "会议永动机",
        "结论是下周再结论。",
    ),
    "网页": (
        "想了解更多内容，请继续阅读。更多精彩内容，敬请期待。",
        "信息留存",
        6,
        "下页诱惑",
        99,
        "下页见",
        "看了三页，终于读完了预告。",
    ),
}


def preview(c, kind, mode):
    text, a, x, b, y, verdict, quip = SAMPLES[kind]
    opt = route(mode, c)
    fun = opt["fun"]
    m = Material(kind, text, note="内置示例 · 仅预览排版")
    r = dict(
        score=23 if fun else None,
        level=1 if fun else None,
        flavor=91,
        verdict=verdict if fun else "依据不足",
        metrics=[[a, x], [b, y]],
        reasons=[
            (
                f"{b}较突出，{a}值得再看一眼。"
                if fun
                else "仅凭这一份样本，很难核实创作过程。"
            ),
            "可结合原始文件和修改记录进一步核实。",
        ],
        boxes=[],
    )
    if kind == "文字" and fun:
        r.update(
            metrics=[[a, x], [b, y], ["情绪稳定", 96], ["问题解决率", 0]],
            reasons=[
                "绕了三圈，问题还在原地。",
                "短句也可能是故意调侃，无法确定来源。",
            ],
        )
    if (
        kind == "文字"
        and c["context_enabled"]
        and opt["tier"] != "快速"
        and (c["context_before"] or c["context_after"])
    ):
        r["context_note"] = (
            f"群聊语境 · 前 {min(2, c['context_before'])} 条 / 后 {min(1, c['context_after'])} 条（排版示例）"
        )
    if opt["detail"]:
        r["reasons"].extend(
            [
                "还需考虑压缩、裁切与后期加工带来的影响。",
                "更可靠的判断需要原始素材和创作过程记录。",
            ]
        )
    if opt["tier"] == "深度":
        r["pipeline"] = "初评 · 深度模型    /    复核 · 复核模型（排版示例）"
    service = pro.selected(c, kind)
    if opt["tier"] == "快速" or (opt["tier"] == "深度" and c["assist"]):
        r["professional"] = service + " · 排版示例，未发起请求"
        if opt["tier"] == "快速" and service in pro.ENV:
            r.update(
                metrics=[],
                score=None,
                level=None,
                flavor=None,
                verdict="示例标签",
                reasons=["这里展示检测器返回的分类摘要。"],
            )
    review = (
        (quip if fun else "建议先核对原始文件。")
        if c["fun" if fun else "formal"]
        else ""
    )
    label = c["label"][:8]
    embedded = "" if c["separate"] else review
    result = {"text": describe(m, opt, r, embedded, label), "extra": []}
    with TemporaryDirectory(prefix="detect-preview-") as d:
        if kind in ("图片", "视频"):
            for i in range(1 if kind == "图片" else 3):
                pic = Image.new("RGB", (540, 300), "#a7dccc")
                g = ImageDraw.Draw(pic)
                g.rectangle((0, 209, 540, 300), fill="#e8b26d")
                g.ellipse((174, 218, 366, 247), fill="#b7804b")
                if kind == "图片":
                    g.ellipse((304, 73, 379, 146), outline="white", width=16)
                    g.rounded_rectangle((192, 54, 332, 176), radius=26, fill="white")
                    g.ellipse(
                        (194, 47, 330, 75), fill="#835133", outline="white", width=8
                    )
                    if c["boxes"] and c["excerpt"]:
                        r["boxes"] = [[345, 535, 660, 748, "悬空间隙"]]
                else:
                    pos = [60, 107, 395][i]
                    g.ellipse((pos, 107, pos + 100, 207), fill="#fb926a")
                    m.stamps.append(0.5 + i)
                path = Path(d) / f"{i}.jpg"
                pic.save(path)
                m.pictures.append(str(path))
        if kind == "语音":
            import math

            m.peaks = [
                abs(math.sin(i * 0.125) * math.cos(i * 0.421)) for i in range(126)
            ]
        if c["picture"]:
            try:
                result["image"] = base64.b64encode(
                    card(m, opt, r, embedded, label)
                ).decode()
            except OSError:
                result["warning"] = "未找到中文字体，已使用文字报告。"
        if c["separate"] and review:
            result["extra"].append(label + "　" + review)
    return result


def resources():
    try:
        font(20, False)
        font(20, True)
        cjk = True
    except OSError:
        cjk = False
    return {
        "中文报告字体": cjk,
        "FFmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "QQ SILK 解码": bool(importlib.util.find_spec("pilk")),
        "PDF 文本提取": bool(importlib.util.find_spec("pypdf")),
    }


class Invalid(Exception):
    pass


class Studio:
    def __init__(self, p):
        self.p = p
        self.lock = asyncio.Lock()
        self.render = asyncio.Lock()

    def providers(self, modality=None):
        out = []
        if hasattr(self.p.context, "get_all_providers"):
            for p in self.p.context.get_all_providers():
                try:
                    key = p.meta().id
                except Exception:
                    key = p.provider_config.get("id")
                if key and key not in out:
                    if not modality or media_support(p, modality) is not False:
                        out.append(str(key))
        return out

    def revision(self):
        raw = json.dumps(
            {k: v for k, v in self.p.raw_config.items() if k != "credentials"},
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def patch(self, values):
        if not isinstance(values, dict):
            raise Invalid("请重新加载设置。")
        patch = {}
        for k, v in values.items():
            if k not in FIELDS:
                raise Invalid("包含未知配置。")
            g, spec = FIELDS[k]
            if type(v) is not type(spec["default"]):
                raise Invalid("请检查" + spec["description"])
            if k in BOUNDS and not BOUNDS[k][0] <= v <= BOUNDS[k][1]:
                raise Invalid(spec["description"] + "超出范围。")
            if "options" in spec and v not in spec["options"]:
                raise Invalid("请选择有效选项。")
            if (
                k in ("audio", "vision")
                and v
                and v != self.p.cfg[k]
                and v not in self.providers("audio" if k == "audio" else "image")
            ):
                raise Invalid("所选模型或适配器不支持这种素材。")
            if isinstance(v, str):
                v = v.strip()
                if len(v) > (
                    8000 if spec["type"] == "text" else 8 if k == "label" else 512
                ):
                    raise Invalid(spec["description"] + "过长。")
                if (
                    spec.get("_special")
                    and v
                    and v not in self.providers()
                    and v != self.p.cfg[k]
                ):
                    raise Invalid("所选模型已不可用，请刷新。")
                if (
                    k == "fast_ref"
                    and v
                    and not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", v)
                ):
                    raise Invalid("请填写环境变量名。")
                if k == "fast_url" and v:
                    u = urlsplit(v)
                    if (
                        not u.hostname
                        or u.username is not None
                        or u.password is not None
                        or u.fragment
                        or u.query
                        or not (
                            u.scheme == "https"
                            or u.scheme == "http"
                            and u.hostname in ("localhost", "127.0.0.1", "::1")
                        )
                    ):
                        raise Invalid(
                            "填写 HTTPS 或本机回环服务地址，鉴权使用环境变量。"
                        )
            patch.setdefault(g, dict(self.p.raw_config.get(g) or {}))[k] = v
        return patch

    async def state(self):
        p = self.p
        cfg = options(p.raw_config)
        return dict(
            revision=self.revision(),
            fields={k: v for k, (_, v) in FIELDS.items()},
            bounds=BOUNDS,
            values=cfg,
            providers=self.providers(),
            choices={
                "vision": self.providers("image"),
                "audio": self.providers("audio"),
            },
            deps=await asyncio.to_thread(resources),
            credentials=await asyncio.to_thread(pro.status),
            credential_notes=dict(getattr(p, "credential_notes", {})),
            samples=list(SAMPLES),
            stats=dict(p.stats),
            link_status=link_status(p.context, cfg),
            running=p.active,
            waiting=len(p.pending) - p.active,
        )

    async def execute(self, d):
        if self.p.closed:
            raise Invalid("插件已停用，请刷新。")
        if not isinstance(d, dict):
            raise Invalid("请求格式有误。")
        op = d.get("op")
        if op == "preview":
            kind = d.get("kind")
            mode = d.get("mode")
            if kind not in SAMPLES or mode not in ("正经", "娱乐"):
                raise Invalid("请选择报告模板。")
            c = options({**self.p.raw_config, **self.patch(d.get("values", {}))})
            async with self.render:
                return await asyncio.to_thread(preview, c, kind, mode)
        async with self.lock:
            if op == "state":
                return await self.state()
            if op == "credentials":
                try:
                    await asyncio.to_thread(pro.save, d.get("vendor"), d.get("keys"))
                    getattr(self.p, "credential_notes", {}).pop(d.get("vendor"), None)
                    return dict(credentials=await asyncio.to_thread(pro.status))
                except Exception:
                    raise Invalid("请检查凭据、环境变量或插件数据目录。") from None
            if op != "save":
                raise Invalid("操作不支持。")
            if d.get("revision") != self.revision():
                raise Invalid("设置已在其他页面更改，请刷新后再编辑。")
            conf = self.p.raw_config
            patch = self.patch(d.get("values"))
            updated = options({**conf, **patch})
            targets = {
                pro.selected(updated, k) for k in ("文字", "图片", "视频", "语音")
            }
            local_only = not (targets & set(pro.ENV))
            if (
                updated["tier"] == "快速"
                and local_only
                and (not updated["fast_url"] or pro.LOCAL not in targets)
            ):
                raise Invalid("请先选择专业检测器或填写自定义服务地址。")
            if (
                updated["tier"] == "快速"
                and local_only
                and updated["fast_ref"]
                and not os.getenv(updated["fast_ref"])
            ):
                raise Invalid("请检查快速档的环境变量配置。")
            before = dict(conf)
            try:
                conf.save_config(patch)
            except Exception:
                conf.clear()
                conf.update(before)
                raise Invalid("未能保存，请检查插件配置写入权限。")
            self.p.cfg = options(conf)
            if not self.p.cfg["avoid"]:
                self.p.recent.clear()
            async with self.p.room:
                self.p.room.notify_all()
            return await self.state()

    async def api(self):
        from astrbot.api.web import request

        try:
            return dict(
                status="ok",
                data=await self.execute(await request.json(default={})),
            )
        except Invalid as exc:
            return dict(status="error", message=str(exc))
        except Exception:
            return dict(status="error", message="请检查提交内容和插件状态。")
