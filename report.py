from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .engine import LEVELS

DESIGNS = {
    "文字": (
        "语言系统体检单",
        "LAB / TEXT 01",
        "#fbf8ee",
        "#103f40",
        "#047c72",
        "#e3f0e9",
    ),
    "图片": (
        "图像成分鉴定书",
        "OPTICS / IMG 02",
        "#101f36",
        "#fff9ec",
        "#ffbc55",
        "#233751",
    ),
    "语音": (
        "声带检测报告",
        "STUDIO / MIC 03",
        "#faecd2",
        "#282638",
        "#ae3920",
        "#f0dabb",
    ),
    "视频": (
        "物理法则检测报告",
        "CAM / VID 04",
        "#191d24",
        "#f6f6ed",
        "#cafd5f",
        "#303641",
    ),
    "代码": (
        "自主编程能力鉴定",
        "DEV / SRC 05",
        "#efebff",
        "#251f43",
        "#6240bd",
        "#ddd7f7",
    ),
    "文档": (
        "独立思考能力测评",
        "REVIEW / DOC 06",
        "#f8f2e3",
        "#373127",
        "#ac321b",
        "#ebe2cc",
    ),
    "分析": (
        "来源分析报告",
        "SOURCE / ANALYSIS",
        "#ffffff",
        "#162e52",
        "#215bc8",
        "#eaf2fe",
    ),
}


@lru_cache(maxsize=24)
def font(size, bold):
    for f in (
        ["NotoSansCJK-Bold.ttc", "msyhbd.ttc", "PingFang.ttc"]
        if bold
        else ["NotoSansCJK-Regular.ttc", "msyh.ttc", "PingFang.ttc"]
    ):
        for p in (
            Path("/usr/share/fonts/opentype/noto") / f,
            Path("C:/Windows/Fonts") / f,
            Path("/System/Library/Fonts") / f,
        ):
            if p.exists():
                return ImageFont.truetype(
                    str(p), size, index=2 if f.startswith("Noto") else 0
                )
    raise OSError("no CJK font")


def show(n):
    return "未知" if n is None else f"{n}/100"


def describe(m, opt, r, review, label):
    level = "未知" if r["level"] is None else LEVELS[r["level"]]
    head = f"今日鉴定 · {opt['tier']} · {m.kind} · " + (
        "娱乐" if opt["fun"] else "正经"
    )
    parts = [
        head,
        m.note,
        r["verdict"],
        "AI 嫌疑 " + show(r["score"]) + " · " + level,
        "人机味 " + show(r["flavor"]),
    ]
    if r.get("context_note"):
        parts.append(r["context_note"])
    if r.get("professional"):
        parts.append(r["professional"])
    if r.get("pipeline"):
        parts.append(r["pipeline"])
    if r.get("reviewed"):
        parts.append("已完成复核")
    if r.get("review_failed"):
        parts.append("仅初评 · 复核未完成")
    if opt["fun"]:
        parts += ["　".join(f"{k} {v}" for k, v in r["metrics"])]
    parts.extend(r["reasons"])
    if review:
        parts.append(label + "　" + review)
    parts.append("风格与来源分开判断，评分不代表真实概率。")
    return "\n".join(parts)


def card(m, opt, r, review, label):
    fun = opt["fun"]
    kind = m.kind if m.kind != "网页" else "文档"
    title, code, paper, ink, accent, panel = DESIGNS[kind if fun else "分析"]
    if not fun:
        title = m.kind + title

    # Fit evidence and commentary before drawing. Only source excerpts are previews.
    def wrap(value, width, size, bold=False):
        f = font(size, bold)
        text = " ".join(str(value).split())
        lines = []
        while text:
            lo, hi = 1, min(128, len(text))
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if f.getlength(text[:mid]) <= width:
                    lo = mid
                else:
                    hi = mid - 1
            if lo < len(text) and lo > 1 and text[lo] in "，。！？、；：）】”":
                lo -= 1
            lines.append(text[:lo])
            text = text[lo:]
        return lines

    metrics = r["metrics"] if fun else []
    reasons = [wrap(v, 884, 30) for v in r["reasons"] if v]
    remarks = wrap(review, 665, 31, True)
    extra = []
    for note in [
        m.note,
        r.get("context_note"),
        r.get("professional"),
        r.get("pipeline"),
        "    ".join(f"{i + 1}  {b[-1]}" for i, b in enumerate(r["boxes"])),
    ]:
        if note:
            extra.extend(wrap(note, 955, 23, True))
    divider = max(688, 609 + len(extra) * 34)
    reasons_y = divider + 105 + len(metrics) * 66
    score_y = max(1074, reasons_y + sum(44 * len(lines) + 13 for lines in reasons) + 10)
    review_y = score_y + 160
    review_h = max(136, 46 + 45 * len(remarks))
    footer = review_y + review_h + 34
    if footer > 7500:
        raise ValueError("oversized report")
    image = Image.new("RGB", (1080, footer + 40), paper)
    d = ImageDraw.Draw(image)

    def box(x, y, w, h, color, radius=16):
        d.rounded_rectangle((x, y, x + w, y + h), radius, fill=color)

    def line(x, y, x2, y2, color, w=2):
        d.line((x, y, x2, y2), fill=color, width=w)

    def string(x, y, s, size=32, color=ink, bold=False, width=960, anchor="lm"):
        s = str(s).replace("\n", " ")
        while size > 22 and font(size, bold).getlength(s) > width:
            size -= 2
        f = font(size, bold)
        if f.getlength(s) > width:
            s = s[: width // 10]
            while s and f.getlength(s + "…") > width:
                s = s[:-1]
            s += "…"
        d.text((x, y), s, fill=color, font=f, anchor=anchor)

    def flow(x, y, s, w, n, z, color=ink, bold=False):
        s = " ".join(s.split())
        f = font(z, bold)
        for i in range(n):
            if not s:
                break
            k = 1
            while k < len(s) and f.getlength(s[: k + 1]) <= w:
                k += 1
            val = s[:k]
            s = s[k:]
            if s and i == n - 1:
                val = val[:-1] + "…"
            string(x, y + i * (z + 14), val, z, color, bold, w)

    def fish(x, y, a, b):
        d.ellipse((x, y - 20, x + 55, y + 19), fill=a)
        d.polygon([(x + 42, y), (x + 68, y - 17), (x + 68, y + 17)], fill=a)
        for i in [13, 31]:
            d.ellipse((x + i, y - 8, x + i + 5, y - 2), fill=b)
        d.arc((x + 17, y - 6, x + 30, y + 8), 0, 180, fill=b, width=3)
        d.ellipse((x + 4, y - 29, x + 10, y - 23), fill=a)

    def tile(p, x, y, w, h, mark=False):
        with Image.open(p) as im:
            im = ImageOps.contain(im.convert("RGB"), (w, h))
            left = x + (w - im.width) // 2
            t = y + (h - im.height) // 2
            image.paste(im, (left, t))
            for i, (x1, y1, x2, y2, name) in enumerate(r["boxes"] if mark else []):
                a = left + round(im.width * x1 / 1000)
                b = t + round(im.height * y1 / 1000)
                d.rectangle(
                    (
                        a,
                        b,
                        left + round(im.width * x2 / 1000),
                        t + round(im.height * y2 / 1000),
                    ),
                    outline="#ff8734",
                    width=5,
                )
                d.ellipse((a - 14, b - 14, a + 14, b + 14), fill="white")
                string(a, b, i + 1, 20, "#241e1b", True, 27, "mm")

    box(0, 0, 1080, 13, accent, 0)
    fish(56, 69, accent, paper)
    string(146, 68, "今日鉴定", 36, ink, True)
    line(320, 51, 320, 86, ink)
    string(
        346,
        70,
        ("娱乐鉴定" if fun else "正经鉴定") + "    /    " + opt["tier"],
        28,
        ink,
        True,
    )
    string(1020, 70, code, 25, ink, True, 330, "rm")
    line(56, 116, 1024, 116, accent)
    string(56, 192, title, 65, ink, True, 746)
    string(
        1020,
        194,
        (
            "仅初评·复核未完成"
            if r.get("review_failed")
            else "已完成复核"
            if r.get("reviewed")
            else m.kind + "送检"
        ),
        28,
        accent,
        True,
        232,
        "rm",
    )
    box(56, 260, 968, 310, panel)
    if not opt.get("excerpt", True):
        string(540, 375, m.kind + " · 素材已隐藏", 40, accent, True, 840, "mm")
        string(540, 458, "报告仅展示鉴定结果", 28, ink, False, 820, "mm")
    elif m.kind == "图片":
        tile(m.pictures[0], 56, 260, 968, 310, True)
    elif m.kind == "视频":
        for i, ix in enumerate(
            [0, len(m.pictures) // 2, len(m.pictures) - 1][: min(3, len(m.pictures))]
        ):
            tile(m.pictures[ix], 68 + i * 319, 275, 305, 226)
            string(
                220 + i * 319, 532, f"{m.stamps[ix]:.2f} s", 26, ink, True, 280, "mm"
            )
    elif m.kind == "语音":
        box(56, 260, 968, 310, "#282638")
        peak = max(max(m.peaks), 1)
        for i, v in enumerate(m.peaks):
            x = 80 + round(i * 917 / len(m.peaks))
            height = 3 + round(102 * v / peak)
            line(x, 415 - height, x, 415 + height, "#ffb761" if i % 3 else "#ff7950", 5)
    elif kind == "代码" and fun:
        box(56, 260, 968, 310, ink)
        for i, col in enumerate(["#fa8f74", "#ffe793", "#95ddc9"]):
            d.ellipse((91 + 32 * i, 288, 107 + 32 * i, 304), fill=col)
        for i, t in enumerate(m.text.splitlines()[:5]):
            string(
                95,
                353 + i * 44,
                f"{i + 1:02}    {t}",
                28,
                "#dab8fd" if i % 2 else "#eff6ec",
                False,
                875,
            )
    else:
        string(94, 310, "送检原文    /    " + m.kind, 28, accent, True)
        flow(94, 378, m.text, 884, 4, 38, ink, True)
    for i, text in enumerate(extra):
        string(60, 605 + i * 34, text, 23, ink if i == 0 else accent, i > 0, 962)
    line(56, divider, 1024, divider, accent)
    for i, (k, v) in enumerate(metrics):
        y = divider + 49 + i * 66
        string(64, y, k, 31, ink, True, 303)
        box(393, y - 8, 425, 16, panel, 7)
        if v:
            box(393, y - 8, int(4.25 * v), 16, accent, 7)
        string(1010, y, str(v) + " / 100", 31, ink, True, 180, "rm")
    string(
        60,
        reasons_y - 56,
        "判断依据与局限" if not fun else "鉴定依据",
        33,
        accent,
        True,
    )
    y = reasons_y
    for i, lines in enumerate(reasons, 1):
        string(62, y, f"{i:02d}", 24, accent, True, 55)
        for text in lines:
            string(126, y, text, 30, ink, False, 889)
            y += 44
        y += 13
    box(56, score_y, 968, 134, panel)
    string(
        82,
        score_y + 39,
        "人机味  " + show(r["flavor"]) + "     AI 嫌疑  " + show(r["score"]),
        28,
        ink,
        True,
        525,
    )
    string(
        82,
        score_y + 90,
        "参与程度    " + ("未知" if r["level"] is None else LEVELS[r["level"]]),
        29,
        ink,
        True,
        509,
    )
    string(992, score_y + 63, r["verdict"], 49, accent, True, 393, "rm")
    if remarks:
        box(56, review_y, 968, review_h, ink)
        center = review_y + review_h // 2
        fish(88, center, paper, ink)
        string(182, center, label, 30, paper, True, 120)
        for i, text in enumerate(remarks):
            string(
                320,
                center - (len(remarks) - 1) * 22.5 + i * 45,
                text,
                31,
                paper,
                True,
                672,
            )
    else:
        string(
            62,
            review_y + 50,
            "风格分只描述表达效果。"
            if fun
            else "需结合原文件、创作过程和来源记录核实。",
            29,
            ink,
            True,
        )
    string(56, footer, "模型评分不代表真实概率", 24, ink)
    string(
        1020,
        footer,
        "FISH LAB    /    " + ("PLAY" if fun else "ANALYSIS"),
        23,
        ink,
        True,
        410,
        "rm",
    )
    out = BytesIO()
    image.save(out, "JPEG", quality=92)
    return out.getvalue()
