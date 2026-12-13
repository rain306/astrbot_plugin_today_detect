"""Opt-in detector adapters. Never pass vendor responses to the page or LLM."""

import asyncio
import hashlib
import hmac
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import aiohttp

from .media import Notice

ZHU = "腾讯朱雀"
ALI = "阿里云"
LOCAL = "自定义服务"
ENV = {
    ZHU: ("MAKERS_MODELS_KEY",),
    ALI: ("ALIBABA_CLOUD_ACCESS_KEY_ID", "ALIBABA_CLOUD_ACCESS_KEY_SECRET"),
}
TEXT = ("文字", "文档", "网页")


NATIVE_KEYS = {
    ZHU: ("zhuque_api_key",),
    ALI: ("aliyun_access_key_id", "aliyun_access_key_secret"),
}


async def import_native(config):
    """Consume write-only inputs on load. Never merge half a key pair."""
    raw = config.get("credentials")
    if not isinstance(raw, dict) or not any(raw.values()):
        return {}
    notes = {}
    config["credentials"] = {k: "" for keys in NATIVE_KEYS.values() for k in keys}
    try:
        for vendor, keys in NATIVE_KEYS.items():
            values = [
                v.strip() if isinstance(v, str) else ""
                for v in (raw.get(k) for k in keys)
            ]
            if not any(values):
                continue
            if any(os.getenv(k) for k in ENV[vendor]):
                notes[vendor] = "环境变量优先，本次未替换凭据。"
                continue
            try:
                await asyncio.to_thread(save, vendor, values)
            except ValueError:
                notes[vendor] = "凭据未更新，请完整填写同一组有效凭据。"
            except Exception:
                notes[vendor] = "凭据未更新，请检查插件数据目录权限。"
    finally:
        if hasattr(config, "save_config_async"):
            try:
                if await config.save_config_async() is False:
                    notes["配置"] = "配置已发生变化，请检查凭据输入框是否已清空。"
            except Exception:
                notes["配置"] = "清空凭据输入框失败，请检查配置文件权限并清空后保存。"
    return notes


def selected(c, kind):
    return c[
        (
            "quick_text"
            if kind in TEXT
            else (
                "quick_image"
                if kind == "图片"
                else "quick_video"
                if kind == "视频"
                else "quick_other"
            )
        )
    ]


def store_path():
    from astrbot.api.star import StarTools

    return StarTools.get_data_dir("astrbot_plugin_today_detect") / "professional.json"


def load_file():
    try:
        return json.loads(store_path().read_text("utf8"))
    except (ImportError, FileNotFoundError):
        return {}


def credentials(name):
    env = [os.getenv(k, "").strip() for k in ENV[name]]
    if any(env):
        return ("环境变量", env) if all(env) else ("环境变量不完整", [])
    vals = load_file().get(name, [])
    if (
        isinstance(vals, list)
        and len(vals) == len(env)
        and all(isinstance(v, str) and v for v in vals)
    ):
        return "本插件已保存", vals
    return "未配置", []


def status():
    return {name: credentials(name)[0] for name in ENV}


def save(name, values):
    if name not in ENV or not isinstance(values, list) or len(values) != len(ENV[name]):
        raise ValueError
    if any(os.getenv(k) for k in ENV[name]):
        raise ValueError
    if not all(
        isinstance(v, str) and "*" not in v and re.fullmatch(r"[!-~]{6,1024}", v)
        for v in values
    ):
        raise ValueError
    data = load_file()
    data[name] = values
    path = store_path()
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf8"
    ) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(s):
    return hashlib.sha256(s if isinstance(s, bytes) else s.encode()).hexdigest()


def mac(k, s):
    return hmac.digest(k, s.encode(), "sha256")


def canon(h):
    return "".join(f"{k}:{h[k]}\n" for k in sorted(h))


def rpc(keys, action, region, body):
    host = f"green-cip.{region}.aliyuncs.com"
    sha = digest(body)
    h = {
        "host": host,
        "content-type": "application/x-www-form-urlencoded",
        "x-acs-action": action,
        "x-acs-date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "x-acs-version": "2022-03-02",
        "x-acs-content-sha256": sha,
        "x-acs-signature-nonce": uuid.uuid4().hex,
    }
    if len(keys) > 2 and keys[2]:
        h["x-acs-security-token"] = keys[2]
    names = ";".join(sorted(h))
    canonical = f"POST\n/\n\n{canon(h)}\n{names}\n{sha}"
    sig = mac(keys[1].encode(), "ACS3-HMAC-SHA256\n" + digest(canonical)).hex()
    h["authorization"] = (
        f"ACS3-HMAC-SHA256 Credential={keys[0]},SignedHeaders={names},Signature={sig}"
    )
    return "https://" + host + "/", h


def upload_request(t):
    endpoint = re.sub(r"^https?://", "", t["OssInternetEndPoint"]).rstrip("/")
    match = re.fullmatch(r"oss-(cn-[a-z0-9-]+)\.aliyuncs\.com", endpoint)
    bucket = t["BucketName"]
    obj = t["FileNamePrefix"] + uuid.uuid4().hex + ".jpg"
    if (
        not match
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
        or not re.fullmatch(r"[a-zA-Z0-9_./-]+", obj)
        or ".." in obj
        or obj.startswith("/")
    ):
        raise ValueError
    region = match[1]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    scope = stamp[:8] + "/" + region + "/oss/aliyun_v4_request"
    headers = {
        "content-type": "image/jpeg",
        "x-oss-content-sha256": "UNSIGNED-PAYLOAD",
        "x-oss-date": stamp,
        "x-oss-security-token": t["SecurityToken"],
    }
    canonical = f"PUT\n/{bucket}/{obj}\n\n{canon(headers)}\n\nUNSIGNED-PAYLOAD"
    key = ("aliyun_v4" + t["AccessKeySecret"]).encode()
    for item in scope.split("/"):
        key = mac(key, item)
    sig = mac(key, f"OSS4-HMAC-SHA256\n{stamp}\n{scope}\n{digest(canonical)}").hex()
    headers["authorization"] = (
        f"OSS4-HMAC-SHA256 Credential={t['AccessKeyId']}/{scope}, Signature={sig}"
    )
    return (
        f"https://{bucket}.{endpoint}/{obj}",
        headers,
        dict(ossBucketName=bucket, ossObjectName=obj, ossRegionId=region),
    )


async def request(session, method, url, headers, data):
    async with session.request(
        method, url, headers=headers, data=data, allow_redirects=False
    ) as resp:
        if resp.status != 200:
            raise Notice(f"专业检测请求未成功（HTTP {resp.status}）。")
        if method == "PUT":
            return
        buf = bytearray()
        async for b in resp.content.iter_chunked(16384):
            buf.extend(b)
            if len(buf) > 1048576:
                raise ValueError
        return json.loads(buf)


async def green(session, keys, region, action, service=None, params=None):
    body = (
        urlencode(
            dict(
                Service=service,
                ServiceParameters=json.dumps(params, ensure_ascii=False),
            ),
            quote_via=quote,
        ).encode()
        if service
        else b""
    )
    url, h = rpc(keys, action, region, body)
    res = await request(session, "POST", url, h, body)
    if str(res.get("Code")) != "200":
        raise Notice("阿里云检测未成功，请检查服务开通情况、地域与权限。")
    return res["Data"]


def zhu_result(r):
    if r.get("status") != "success":
        raise ValueError
    vals = [r["labels_ratio"][str(i)] for i in range(3)]
    if (
        not all(type(v) in (int, float) and 0 <= v <= 1 for v in vals)
        or abs(sum(vals) - 1) > 0.02
    ):
        raise ValueError
    human, ai, maybe = vals
    verdict = (
        "混合信号"
        if max(vals) <= 0.5
        else ["偏人工", "疑似生成", "有疑点"][vals.index(max(vals))]
    )
    return verdict, f"AI 标签 {ai:.1%} · 疑似 {maybe:.1%} · 人工 {human:.1%}"


def ali_result(data):
    known = {
        "aigc": "疑似生成",
        "ugc": "偏人工",
        "nonLabel": "未命中标签",
        "risk_aigc": "疑似生成",
        "risk_fake": "疑似合成",
        "risk_edit": "疑似编辑",
    }
    items = data["Result"]
    if not items or any(i["Label"] not in known for i in items):
        raise ValueError
    tags = []
    for row in items:
        k = row["Label"]
        v = row.get("Confidence")
        if v is not None and not (type(v) in (int, float) and 0 <= v <= 100):
            raise ValueError
        tags.append(
            known[k] + (f" {v:g} 分" if k != "nonLabel" and v is not None else "")
        )
    return known[items[0]["Label"]] if len(items) == 1 else "多项信号", " · ".join(tags)


async def detect(c, m, name):
    source, keys = credentials(name)
    if not keys:
        raise Notice(name + "尚未配置完整凭据，请在「模型与服务」中设置。")
    async with aiohttp.ClientSession(trust_env=False) as session:
        if name == ZHU:
            if m.kind not in TEXT:
                raise ValueError
            body = json.dumps(
                {"text": m.text, "is_merge": True}, ensure_ascii=False
            ).encode()
            return zhu_result(
                await request(
                    session,
                    "POST",
                    "https://ai-gateway.edgeone.link/v1/providers/zhuque-text/classify",
                    {
                        "Authorization": "Bearer " + keys[0],
                        "Content-Type": "application/json",
                    },
                    body,
                )
            )
        if source == "环境变量":
            keys.append(os.getenv("ALIBABA_CLOUD_SECURITY_TOKEN", ""))
        region = "cn-shanghai"
        if m.kind in TEXT:
            content = m.text if len(m.text) <= 5000 else m.text[:2500] + m.text[-2500:]
            verdict, summary = ali_result(
                await green(
                    session,
                    keys,
                    region,
                    "TextModerationPlus",
                    "text_aigc_detector",
                    dict(content=content),
                )
            )
            return verdict, summary + (" · 首尾共 5000 字" if content != m.text else "")
        service = "aigcDetectorForFrame" if m.kind == "视频" else c["ali_image"]
        if service == "aigcDetector_ultra":
            region = "cn-beijing"
        files = m.pictures
        if m.kind not in ("视频", "图片") or not files:
            raise ValueError
        count = min(len(files), c["ali_frames"] if m.kind == "视频" else 1)
        token = await green(session, keys, region, "DescribeUploadToken")
        results = []
        for i in range(count):
            image = files[
                (
                    len(files) // 2
                    if count == 1
                    else round(i * (len(files) - 1) / (count - 1))
                )
            ]
            raw = await asyncio.to_thread(Path(image).read_bytes)
            if not raw.startswith(b"\xff\xd8"):
                raise ValueError
            url, h, params = upload_request(token)
            await request(session, "PUT", url, h, raw)
            results.append(
                ali_result(
                    await green(
                        session, keys, region, "ImageModeration", service, params
                    )
                )
            )
        if m.kind == "图片":
            return results[0]
        hits = sum(a == "疑似生成" for a, b in results)
        return (
            "有疑似帧" if hits else "未见命中"
        ), f"抽检 {count} 帧 · 疑似生成 {hits} 帧 · 仅画面"


def professional_report(name, verdict, summary):
    return dict(
        score=None,
        level=None,
        flavor=None,
        metrics=[],
        boxes=[],
        verdict=verdict,
        professional=name + " · " + summary,
        expert_ok=True,
        reasons=[summary, "只描述送检样本的分类情况，无法据此量化创作参与程度。"],
    )
