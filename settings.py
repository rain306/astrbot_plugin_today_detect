"""One source for WebUI schema and runtime defaults."""

import json
from pathlib import Path

SCHEMA = {}


def group(key, title):
    entries = {}
    SCHEMA[key] = dict(type="object", description=title, items=entries)

    def add(key, title, default, hint="", options=None, kind=None):
        item = dict(
            type=kind or {str: "string", bool: "bool", int: "int"}[type(default)],
            description=title,
            default=default,
        )
        if hint:
            item["hint"] = hint
        if options:
            item["options"] = options
        entries[key] = item
        return item

    return add


a = group("general", "鉴定与报告")
a(
    "mode",
    "默认模式",
    "娱乐",
    "明确要求认真分析、鉴别来源时切换到正经模式。",
    ["娱乐", "正经"],
)
a("tier", "默认档位", "标准", "快速档需配置专用检测服务。", ["快速", "标准", "深度"])
a("detail", "默认详细理由", False, "图片报告会按依据和点评的长度自动增高。")
a("picture", "发送图片报告", True, "缺少中文字体时发送文字。")
a("boxes", "标注可疑区域", True, "仅展示模型给出的有效位置，坐标为参考。")
a("tools", "允许对话模型调用鉴定", True, "仅在对话中明确请求鉴定时使用。")
a(
    "recent_image",
    "自然语言查找近期图片",
    True,
    "说“鉴定一下这张图”时，从当前 QQ 会话最近 50 条消息中查找自己发的图片，支持第几张和倒数第几张。明确引用优先。",
)
a(
    "recent_minutes",
    "近期图片查找范围（分钟）",
    30,
    "从提问时刻向前查找，按发送顺序编号。",
)
a(
    "allow_web",
    "读取用户明确提交的公开网页",
    True,
    "关闭时也停止平台链接与分享卡片鉴定，直接上传的素材不受影响。",
)
a(
    "auto_mode",
    "根据对话选择鉴定模式",
    True,
    "识别认真分析与娱乐吐槽的意图。明确指定娱乐或正经时优先使用指定模式。",
)
a(
    "excerpt",
    "报告展示原始素材",
    True,
    "关闭后隐藏文字摘录、图片、关键帧和波形。鉴定仍会向所选服务提交素材。",
)
a("cooldown", "每位用户请求间隔（秒）", 20)
a("parallel", "同时处理的任务数", 1, "小内存服务器建议保留 1。")
a(
    "queue",
    "最多排队人数",
    3,
    "排队时只保留请求，不提前下载附件。设为 0 时忙碌就提示稍后再试。",
)
a("wait", "排队超时（秒）", 45)
a("seconds", "音频采样上限（秒）", 45, "从开头采样，送入支持原生音频的模型。")
a("limit", "单个素材上限（MB）", 16)
a("frames", "标准视频采样帧数", 6, "深度档加倍，最多 12 帧。")
a("chars", "长文采样总字数", 6000, "超出时等距分段，报告标明采样。")
a("timeout", "单次任务超时（秒）", 90)
a = group("links", "链接与多平台解析")
a(
    "use_multi_parser",
    "联动多平台内容解析",
    True,
    "按需读取分享链接和 QQ 分享卡片，沿用解析插件的平台、内容与会话权限。普通网页和直链使用内置读取。",
)
a(
    "share_default",
    "分享链接默认鉴定对象",
    "自动",
    "指定对象优先。自动优先视频画面，图文动态或文章按内容取配图或正文。综合使用画面或首图与正文。",
    ["自动", "画面", "音轨", "配图", "封面", "文案", "综合"],
)
a(
    "share_timeout",
    "单次平台解析超时（秒）",
    35,
    "包括获取素材与抽帧，受单次任务超时限制。",
)
a(
    "share_prompt",
    "分享素材鉴定提示词",
    "仅评价实际取得的素材。区分分享正文、配图、封面、抽样画面和音轨。不要根据封面或简介推断视频创作方式。综合鉴定时分别说明画面和文字证据，有分歧就保留分歧。作者、平台和页面标签不能证明创作来源。",
    kind="text",
)
a = group("group_context", "群聊上下文")
a(
    "context_enabled",
    "引用群聊文字时参考上下文",
    True,
    "仅限 QQ 群引用的文字。标准、深度档会把筛选后的邻近文字发送给鉴定与复核模型。加“仅原文”可单次关闭。",
)
a("context_before", "向前查看的消息数", 5, "从被引用的消息向前数，填 0 只看后文。")
a(
    "context_after",
    "向后查看的消息数",
    3,
    "截至鉴定请求发出前，填 0 只看前文。前后都填 0 时不读取。",
)
a(
    "context_minutes",
    "前后各自的时间范围（分钟）",
    5,
    "按引用消息的时间计算，条数与时间范围取交集。仅从最近 100 条群消息定位。",
)
a(
    "context_chars",
    "上下文总字数",
    800,
    "不占用送检正文字数，每条最多 240 字，优先保留最近的对话。",
)
a(
    "context_scope",
    "对话范围",
    "群内对话",
    "仅取文字，去掉账号和昵称字段。只看原作者时不读取其他人的文字作为证据。",
    ["群内对话", "只看原作者"],
)
a(
    "context_play",
    "娱乐鉴定的群聊语境提示词",
    "先判断这句在回什么。区分复读、故意模仿客服、反串、玩梗、打断和答非所问。抓一句反差做体检指标，拿腔调开玩笑。会接梗不等于真人，套话也不等于用了 AI。只评价被引用的那句，不评价旁人。",
    kind="text",
)
a(
    "context_formal",
    "正经鉴定的群聊语境提示词",
    "只对正文评估生成、润色迹象。邻近发言只用于理解省略、引用、语气、接梗和模仿，检验替代解释。不能用群友的用词、质疑、复读、附和或作者自述提高 AI 嫌疑分。没有独立证据时保留未知。",
    kind="text",
)
a = group("models", "模型与检测服务")
for k, title, hint in [
    ("standard", "标准鉴定", "留空跟随当前会话主模型。"),
    ("deep", "深度鉴定", "留空跟随标准鉴定。"),
    (
        "vision",
        "图片与视频专用模型",
        "标准档使用此模型。深度模型声明支持图片时，深度档优先使用深度模型。",
    ),
    (
        "audio",
        "原生音频模型",
        "留空跟随当前档位，需支持原声音频。AstrBot 4.30.4 的 Responses 适配器不传入原声。",
    ),
    (
        "review",
        "深度交叉复核",
        "支持视觉的复核模型会同时看到图片或视频帧。留空时仅在专业辅助成功后由初评模型复核。",
    ),
]:
    a(k, title, "", hint)["_special"] = "select_provider"
a(
    "deep_override",
    "深度档模型名覆盖（可选）",
    "",
    "仅用于所选 OpenAI Responses 服务，不会修改全局模型。",
)
for k, title, default in [
    ("deep_effort", "深度推理强度", "default"),
    ("review_effort", "复核推理强度", "medium"),
]:
    a(
        k,
        title,
        default,
        "仅用于 Responses，按所选模型能力配置。",
        ["default", "none", "minimal", "low", "medium", "high", "xhigh"],
    )
a(
    "fast_url",
    "专用检测服务地址",
    "",
    "选择自定义服务时使用。仅限管理员信任的本地服务或 HTTPS 地址，接口见说明。",
)
a("fast_ref", "专用检测服务密钥的环境变量名", "", "无鉴权可留空。")
a(
    "review_fallback",
    "复核不可用时保留初评",
    True,
    "报告会标记复核未完成，不会当作通过复核。",
)
a("minimum", "正经模式最少文字数", 15, "少于此字数时直接提示依据不足，跳过评分与点评。")
a(
    "prompts",
    "正经鉴定提示词",
    "仅依据送检内容。先列支持与反对证据，再考虑压缩、剪辑、写作习惯等替代解释。生成嫌疑、参与程度和风格要分开。证据不足时返回未知，不能由某种语气断言作者身份。",
    kind="text",
)
a(
    "play",
    "娱乐鉴定提示词",
    "像一本正经的体检单。挑出样本里最有趣的矛盾，自拟 3 到 5 个贴合样本的短指标。语言可以检测转人工难度、有效信息、正确废话，视频可以检测牛顿认可度。最后给短而荒诞的结论，如鉴定为人机、已掌握元音。别把玩笑当作真实来源证据。",
    kind="text",
)
a(
    "verify",
    "复核提示词",
    "逐项检查首份报告的证据和推断是否相称。保留有依据的细节，指出不确定性。未直接看到的媒体只按摘要审阅，不新增观察。",
    kind="text",
)
a = group("comment", "人格点评")
a("comment_timeout", "点评超时（秒）", 15, "超时保留鉴定报告。")
a("label", "点评名称", "鱼评")
a("follow", "跟随当前会话人格", True)
a("separate", "单独发送点评", False, "关闭时直接印在报告内。")
a("avoid", "同一会话避免重复点评", True)
for key, name, enabled, prompt, examples in [
    (
        "fun",
        "娱乐",
        True,
        "用当前人格即兴说一句有梗的短评，抓住样本细节或 AI 参与和人机味之间的反差，抽象、反讽、出其不意任选其一。吐槽这句话或作品，不给人定性。不解释笑点。参考节奏，别照抄。",
        "虽然你说的话不是 AI 生成的，但这并不代表你就是人类了。人话就是，你是人机吗？\n好消息，没用 AI。坏消息，这真是你自己说的。\n这 AI 神了，人里人气的，图灵得站起来看。\n你甚至不愿意把「以下是为您生成的内容」删一下。\n这句话放在任何一个问题下面都成立，包括我问你吃没吃饭。\n样本太少了，你再说两句，我看看能不能确诊。\n左手六根右手四根，合起来倒是没毛病。\n牛顿看完把棺材板从里面焊上了。",
    ),
    (
        "formal",
        "正经",
        False,
        "保持当前人格的自然语气，简短说明最有价值的一条证据、局限或核实方法。不要玩梗或嘲讽，不要把推测说成事实。",
        "这几句话有些模板化，但太短了，单凭语气还不好判断。\n边缘也可能是压缩造成的，有原图会更好判断。",
    ),
]:
    a(key, name + "点评", enabled)
    a(key + "_model", name + "点评模型", "", "留空跟随当前主模型。")["_special"] = (
        "select_provider"
    )
    a(key + "_prompt", name + "点评提示词", prompt, kind="text")
    a(key + "_examples", name + "点评示例", examples, kind="text")


BOUNDS = {
    "share_timeout": (5, 120),
    "context_before": (0, 20),
    "context_after": (0, 20),
    "context_minutes": (1, 60),
    "context_chars": (80, 3000),
    "parallel": (1, 4),
    "queue": (0, 20),
    "wait": (5, 180),
    "timeout": (10, 240),
    "seconds": (5, 120),
    "cooldown": (0, 3600),
    "limit": (1, 40),
    "frames": (3, 12),
    "chars": (400, 20000),
    "minimum": (1, 150),
    "comment_timeout": (3, 60),
}
a = group("expert", "专业检测服务")
for key, title, choices in [
    ("quick_text", "文字、文档与网页", ["腾讯朱雀", "阿里云"]),
    ("quick_image", "图片", ["阿里云"]),
    ("quick_video", "视频抽帧", ["阿里云"]),
    ("quick_other", "代码与语音", []),
]:
    a(
        key,
        title + "检测器",
        "自定义服务",
        "快速档和深度辅助共用。选择云服务后会发送该类采样素材。",
        ["自定义服务", *choices, "关闭"],
    )
a(
    "ali_image",
    "阿里云图片鉴别版本",
    "aigcDetector",
    "基础版、专业版、旗舰版依次对应列表三项。旗舰版使用北京，其他使用上海。",
    ["aigcDetector", "aigcDetector_pro", "aigcDetector_ultra"],
)
a("ali_frames", "阿里云视频抽检帧数", 1, "默认只检中间帧。多帧等距选取，逐帧计费。")
a(
    "assist",
    "深度档使用专业检测辅助复核",
    False,
    "使用对应类型的检测器。初评独立进行，专业摘要仅供第二次判断参考。",
)
a(
    "expert_timeout",
    "专业检测超时（秒）",
    18,
    "含上传和所有抽帧请求，同时受总超时限制。",
)
BOUNDS.update(recent_minutes=(1, 120), ali_frames=(1, 6), expert_timeout=(3, 60))
a = group("credentials", "专业检测凭据（选填）")
for key, label in (
    ("zhuque_api_key", "腾讯朱雀 API Key（Makers Models Key）"),
    ("aliyun_access_key_id", "阿里云 AccessKey ID"),
    ("aliyun_access_key_secret", "阿里云 AccessKey Secret"),
):
    hint = "留空保留已有凭据。保存并重载后转存到插件数据目录，输入框恢复为空，可在插件视图查看配置状态。环境变量优先。"
    if key.startswith("aliyun_"):
        hint = "更换时请同时填写 ID 和 Secret。" + hint
    a(key, label, "", hint)["secret"] = True

FIELDS = {
    k: (g, v)
    for g, section in SCHEMA.items()
    for k, v in section["items"].items()
    if not v.get("secret")
}
for k, (lo, hi) in BOUNDS.items():
    spec = FIELDS[k][1]
    spec["hint"] = (
        spec.get("hint", "") + f" 默认 {spec['default']}，可设 {lo}–{hi}。"
    ).strip()


def options(config):
    out = {}
    for k, (g, spec) in FIELDS.items():
        default = spec["default"]
        value = (config.get(g) or {}).get(k, default)
        if type(value) is not type(default) or (
            "options" in spec and value not in spec["options"]
        ):
            value = default
        if k in BOUNDS:
            lo, hi = BOUNDS[k]
            value = max(lo, min(hi, value))
        if isinstance(value, str):
            value = value.strip() or default
        out[k] = value
    return out


if __name__ == "__main__":
    Path(__file__).with_name("_conf_schema.json").write_text(
        json.dumps(SCHEMA, ensure_ascii=False, indent=2), encoding="utf8"
    )
