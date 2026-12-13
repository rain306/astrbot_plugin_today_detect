"""Optional image-only detector for Today Detect v0.2.0. Binds to loopback."""

import asyncio
import base64
import hashlib
import hmac
import io
import os
import sys
import urllib.request
from pathlib import Path

import numpy as np
import onnxruntime as ort
from aiohttp import web
from PIL import Image, ImageOps

FILE = Path(__file__).with_name("model_quantized.onnx")
URL = "https://huggingface.co/onnx-community/ai-image-detection-ONNX/resolve/main/onnx/model_quantized.onnx"
SHA = "11a8189f453b9bd7f3bbb6527f8aa5a116e6b6559ca933951ed434abf6ac8d95"
MAX_SIZE = 100 * 1024 * 1024


def checked(data):
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("权重校验未通过，请核对模型页上的版本和 SHA256。")
    return data


def download():
    with urllib.request.urlopen(URL, timeout=90) as response:
        return checked(response.read(MAX_SIZE + 1))


def session(data):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(
        checked(data), sess_options=options, providers=["CPUExecutionProvider"]
    )


def assess(model, data):
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as im:
        if im.width * im.height > 16000000 or min(im.size) < 32:
            raise ValueError("resolution")
        rgb = (
            ImageOps.exif_transpose(im)
            .convert("RGB")
            .resize((224, 224), Image.Resampling.BILINEAR)
        )
        x = np.asarray(rgb, dtype=np.float32) / 127.5 - 1
    outputs = model.run(
        None,
        {model.get_inputs()[0].name: np.ascontiguousarray(x.transpose(2, 0, 1)[None])},
    )
    z = np.asarray(outputs[0], dtype=np.float64).reshape(-1)
    if z.size != 2 or not np.all(np.isfinite(z)):
        raise ValueError("output")
    q = np.exp(z - z.max())
    n = round(100 * float(q[1] / q.sum()))
    return dict(
        score=None,
        level=None,
        flavor=None,
        metrics=[["合成类分", n]],
        reasons=[
            f"样例模型的合成类别得分为 {n}/100。只评估图像特征，无法估算 AI 参与比例。",
            "转发压缩、截图、插画和新一代生成图都可能误判。",
        ],
        verdict="单模型参考",
        boxes=[],
    )


def build(model, key):
    lock = asyncio.Lock()

    async def handler(req):
        if key and not hmac.compare_digest(
            req.headers.get("Authorization", "").encode(), ("Bearer " + key).encode()
        ):
            raise web.HTTPUnauthorized()
        if req.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        if lock.locked():
            raise web.HTTPServiceUnavailable()
        async with lock:
            try:
                payload = await req.json()
                if not isinstance(payload, dict):
                    raise ValueError()
                items = payload.get("media")
                if (
                    payload.get("kind") != "图片"
                    or not isinstance(items, list)
                    or len(items) != 1
                ):
                    return web.json_response(
                        dict(
                            score=None,
                            level=None,
                            flavor=None,
                            metrics=[],
                            boxes=[],
                            verdict="仅支持图片",
                            reasons=[
                                "这个快速服务只接收单张图片，请使用标准档处理其他素材。"
                            ],
                        )
                    )
                image = base64.b64decode(items[0], validate=True)
                result = await asyncio.to_thread(assess, model, image)
            except (ValueError, TypeError, OSError, Image.DecompressionBombError):
                raise web.HTTPBadRequest()
            return web.json_response(result)

    async def health(req):
        return web.json_response({"ready": True, "accepts": ["image"]})

    app = web.Application(client_max_size=24 * 1024 * 1024)
    app.router.add_get("/health", health)
    app.router.add_post("/detect", handler)
    return app


if __name__ == "__main__":
    if sys.argv[1:] == ["download"]:
        if FILE.exists():
            checked(FILE.read_bytes())
        else:
            data = download()
            with FILE.open("xb") as f:
                f.write(data)
        print("权重校验通过")
    else:
        if not FILE.exists():
            sys.exit("请先运行 python service.py download")
        web.run_app(
            build(session(FILE.read_bytes()), os.environ.get("TODAY_IMAGE_KEY", "")),
            host="127.0.0.1",
            port=18765,
            access_log=None,
        )
