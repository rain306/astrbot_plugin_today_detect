# 今日鉴定 · 可选本地图片检测服务

用于为快速档配置本地图片检测。这个独立示例只处理单张图片，采用 [ONNX Community 的量化 ViT 分类器](https://huggingface.co/onnx-community/ai-image-detection-ONNX)，CPU 即可。压缩包不含权重，首次下载约 87.3 MB。该模型与 CIFAKE 数据有关，只适合体验接入流程。对二次元、聊天截图、转发图、局部编辑与新一代生成器没有可靠的准确率保证。

**日常使用**　只需标准和深度档时可跳过本页。在「专业检测与深度辅助」中仅将图片检测器设为自定义服务，其他类型选择关闭。快速档和启用专业辅助的深度档都会调用所选服务。不要把服务暴露到公网。插件使用标准档时仍按配置调用大模型。

## 1. 准备独立环境

解压到持久目录，在含 service.py 的目录打开终端。推荐 64 位 Python 3.11 或 3.12。首次安装需要连通 PyPI 和 Hugging Face。不要在 AstrBot 的 Python 环境里安装这组依赖。

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe service.py download
.\.venv\Scripts\python.exe service.py
```

### Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python service.py download
.venv/bin/python service.py
```

启动命令会一直占用当前终端，退出用 Ctrl+C。下载时和每次启动时都会对照 [模型文件页](https://huggingface.co/onnx-community/ai-image-detection-ONNX/blob/main/onnx/model_quantized.onnx) 上的 SHA256 校验文件。如果云端无法访问模型页，可以在联网环境先下载同一份权重，把 model_quantized.onnx 放到 service.py 旁边。遇到校验不符，请核对具体模型及版本。

## 2. 验证并连接

1. 另开终端，执行 `curl http://127.0.0.1:18765/health`，或在 Windows 运行 `Invoke-RestMethod http://127.0.0.1:18765/health`。确认 ready 为 true。
2. 在 AstrBot 打开「今日鉴定 → 视图 → 模型与服务 → 专用检测服务地址」。填写 `http://127.0.0.1:18765/detect`，密钥环境变量名留空，保存。默认档位保留标准。
3. 给机器人发一张可公开的样图，再引用图片发送 `/今日鉴定 快速 不点评`。看到「单模型参考」和合成类别得分即可。选择「不点评」可以跳过插件的额外点评模型请求。
4. 分类器只给出二分类强度，报告保留「参与程度未知」和「人机味未知」。合成类得分 90 不代表作品有 90% 的部分由 AI 制作。文字、音频、视频请改用标准档。

**可选鉴权**　要启用鉴权，请在服务和 AstrBot 进程环境中分别设置同一个随机密钥，变量名为 TODAY_IMAGE_KEY。在插件中只填写变量名 TODAY_IMAGE_KEY，密钥不要写进地址。更新环境变量后要让相应进程重新读取。服务默认只监听 IPv4 回环，单并发，接口限制 24 MiB 的 JSON 请求体。

## 3. AstrBot 使用 Docker 时

容器内的 127.0.0.1 指向容器自身。可以让独立服务容器共享 AstrBot 的网络命名空间，同时保留独立进程和文件系统。以下命令在 Linux 宿主机执行，假设主容器名为 astrbot，请按实际名称替换。不要映射 18765 到宿主机。

```sh
docker build -t today-image-example:1 .
docker run --rm -v "$PWD:/weights" --entrypoint sh today-image-example:1 -c 'python service.py download && cp -n model_quantized.onnx /weights/'
docker run -d --name today-image-example --network container:astrbot --cpus 1 --restart unless-stopped -v "$PWD/model_quantized.onnx:/app/model_quantized.onnx:ro" today-image-example:1
docker exec astrbot python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:18765/health',timeout=5).read())"
```

按第 2 节填写回环地址。若主容器重建导致网络命名空间变化，需要让检测服务重新加入新容器的网络。检测服务和 AstrBot 在不同机器时，回环地址不可用。请使用有访问控制和有效证书的 HTTPS 服务，设置鉴权，确认允许处理的素材范围。

## 4. 排查与停用

- 无法连接时先从 AstrBot 所在环境请求 /health。服务启动后才可发起检测，专业检测默认超时为 18 秒，可在插件设置中调整。
- Windows 导入 onnxruntime 报 DLL 缺失，可检查 64 位 Python 和 Microsoft Visual C++ 运行库。请使用独立环境，避免与系统里已有的 GPU 版运行库混用。
- 若报告只显示文字，请检查 AstrBot 容器的中文字体。服务只返回 JSON，图片报告由插件绘制。
- 要停用时先把默认档切回标准，清空服务地址与变量名并保存，再停止独立服务。Docker 用户执行 `docker stop today-image-example`。无需删除聊天记录或修改人格。

## 5. 接其他服务

插件发起 JSON POST，字段为 kind、text、times 和 media。media 是 Base64 数组。返回体由 score、level、flavor、metrics、verdict、reasons、boxes 构成，具体例子见 service.py。第三方厂商通常要单独实现签名、上传、轮询、结果转换。不要把第三方的原始 API 地址直接填入这个输入框。插件目前仅把视频采样帧发送给快速档，无法传递完整视频和原始音轨。
