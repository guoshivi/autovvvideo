# macOS 部署说明（Apple Silicon / Intel，无 NVIDIA 显卡）

原项目是给 Windows + NVIDIA CUDA 写的。这份文档记录**在 macOS 上用 MPS / CPU 跑通**的完整做法，
所有依赖都已装在本机，下面是复现步骤和与 Windows 版的差异。

## 和 Windows 版的差异一览

| 项目 | Windows 版 | macOS 版 |
|---|---|---|
| 推理设备 | CUDA + BF16 | Apple MPS（自动降 float32），无 MPS 时 CPU |
| 索引切片 | NVENC + `scale_cuda` | libx264（CPU），跳过所有 CUDA 滤镜 |
| GPU 预检 | 调用 `nvidia-smi` + ComfyUI 队列 | 无 NVIDIA 时直接跳过（任务仍由内部锁串行） |
| Python 环境 | `.runtime/xxx/Scripts/python.exe` | `.runtime/xxx/bin/python` |
| AAC 编码 | `tools/fdkaac.exe` | `tools/fdkaac`（源码编译） |
| 字体 | `C:/Windows/Fonts/msyh.ttc` | `/System/Library/Fonts/Hiragino Sans GB.ttc`（ASS 用 PingFang SC） |
| 启动 | `launch.vbs` / 桌面图标 | 双击 `start.command` |
| 体检 | `doctor.ps1` | `python3 doctor.py` |
| 原子发布 | `ReplaceIfExists=FALSE` 句柄改名 | `renameatx_np(RENAME_EXCL)` |

## 一、系统依赖

```bash
# 只用于验证，服务本身不需要 ffmpeg 之外的第三方库
./tools/ffmpeg -version      # 已内置（带 drawtext + libx264）
./tools/ffprobe -version
```

`tools/fdkaac` 由源码编译（brew 没有 formula）：

```bash
# fdk-aac 静态库 → fdkaac CLI，产物在 tools/fdkaac
# 编译脚本见 tools/manual-pip.sh 同目录的历史记录；二进制已随项目保留
./tools/fdkaac --help
```

## 二、两套 Python 环境

```bash
# 1) embedding：索引与渲染主进程（torch MPS 版）
uv venv --python 3.13 .runtime/embedding
uv pip install --python .runtime/embedding/bin/python \
  torch==2.14.1 torchvision==0.29.1 torchcodec==0.17.0 \
  sentence-transformers==6.1.0 transformers==5.19.0 \
  huggingface-hub==1.33.0 numpy==2.5.3 safetensors==0.8.0 tokenizers==0.23.3 av==19.0.1 Pillow

# 2) vox：VoxCPM2 配音（Python 3.11，官方清单要求）
uv venv --python 3.11 .runtime/vox
uv pip install --python .runtime/vox/bin/python \
  torch==2.8.0 torchaudio==2.8.0 torchcodec==0.7.0 transformers==4.57.3 voxcpm==2.0.3

# 3) Qwen3-TTS 环境已移除（2026-11-14）：配音只用 Vox，省下约 3.6 GB。
# 如需恢复：uv venv --python 3.13 .runtime/tts && uv pip install \
#   torch==2.13.0 torchaudio==2.11.0 qwen-tts==0.1.1 transformers==4.57.3
```

> 少数纯 Python 老包（`sox` / `argbind` / `jieba` / `oss2` / `antlr4-python3-runtime`）在 macOS 上
> 会因构建沙箱失败，可下载 sdist 手动解包进 `site-packages`（`tools/manual-pip.sh` 是通用脚本）。

## 三、模型（国内直连 HuggingFace 会被重置，走镜像）

```bash
export HF_ENDPOINT=https://hf-mirror.com
python3 tools/download_model.py embedding   # google/embeddinggemma-2      ~1.4 GB
python3 tools/download_vox_model.py         # openbmb/VoxCPM2              ~4.6 GB
```

全部按 `deploy/*_dependencies.json` 里的 revision 与 SHA-256 逐文件校验。

## 四、配置

复制 `config.example.json` 为 `workbench.config.json`，注意 macOS 路径：

```json
{
  "ffmpeg": "./tools/ffmpeg",
  "ffprobe": "./tools/ffprobe",
  "fdk_encoder": "./tools/fdkaac",
  "embedding_python": ".runtime/embedding/bin/python",
  "voxcpm_python": ".runtime/vox/bin/python",
  "font_path": "/System/Library/Fonts/Hiragino Sans GB.ttc",
  "nas_roots": ["/Users/你/素材目录"]
}
```

## 五、启动与体检

```bash
./start.command                 # 双击也可以；自动打开浏览器
python3 doctor.py               # PASS / WARN / FAIL 体检
python3 boot_workbench.py --config workbench.config.json   # 前台启动看日志
```

体检会多一项「豆包云端配音」：没配密钥时是 WARN（不影响 Vox 出片），
配了 API Key 或 AppID + Access Token 才 PASS。

## 五之二、豆包云端（可选，联网）

两处都用火山引擎，但账号体系与接口不同，密钥不能混用：

| 用途 | 服务 | 地址 | 配置位置 |
|---|---|---|---|
| 写文案 | 火山方舟（Ark） | `https://ark.cn-beijing.volces.com/api/v3` | 面板「AI 接口设置」→ 服务商选「豆包 · 火山方舟」 |
| 配音 | 豆包语音合成 | `https://openspeech.bytedance.com/api/v3/tts/unidirectional` | 配音选「豆包（云端）」→「豆包设置」 |

**配音密钥**：新版控制台只要 API Key（`X-Api-Key`）；旧版控制台填 AppID + Access Token
（`X-Api-App-Id` / `X-Api-Access-Key`）。两种都支持，填一种即可。

**两个坑**（实测踩过）：

1. 方舟 Key（`ark-` 开头）只能调大模型，拿去调语音合成会直接回 `45000010 Invalid X-Api-Key`；
2. 方舟账号要在控制台 **开通管理** 里开通具体模型，否则即使 Key 有效、`GET /api/v3/models`
   能列出模型，请求仍返回 `404 ModelNotOpen`。面板会提示「这个模型还没开通」。

落盘位置与权限：

```bash
data/doubao-tts.json         # 600，页面只回显「已配置/未配置」，密钥不回传
data/voice-previews/<id>/    # 试听工作目录；.doubao-secret.json 由子进程读完即删
```

云端配音不需要本地模型，也不需要 `.runtime/vox`；它复用 `embedding_python`
跑 `workbench/doubao_tts_worker.py`（只依赖标准库 + numpy + ffmpeg）。
合成结果是 mp3 分片，worker 会拼起来转成 24 kHz 单声道 PCM16，并复用与 Vox
相同的响度归一化和首尾静音裁剪，所以两种引擎在同一条片子里音量一致。

验证连通性（不需要密钥，401 就说明网络通）：

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  https://openspeech.bytedance.com/api/v3/tts/unidirectional \
  -H 'X-Api-Key: test' -H 'X-Api-Resource-Id: seed-tts-2.0' \
  -H 'Content-Type: application/json' \
  -d '{"req_params":{"text":"hi","speaker":"x","audio_params":{"format":"mp3","sample_rate":24000}}}'
```

## 六、性能参考（Apple M4 / 16 GB）

| 环节 | 实测 |
|---|---|
| EmbeddingGemma-2 文本编码 | ~0.7 s |
| EmbeddingGemma-2 图像编码 | ~0.8 s |
| VoxCPM2 模型载入 | ~66 s（首次） |
| VoxCPM2 生成一句话 | ~105 s（约 3.5 s 音频，48 kHz） |

出片全流程（建索引 → 配音 → 剪辑 → 导出）按素材规模约 10–30 分钟，期间不要同时跑其他大模型任务。

## 七、视频解码（macOS 特有）

`transformers` 用的是 `torchcodec`，而 torchcodec **必须有共享库版 FFmpeg**
（`libavutil.58.dylib` 这类），静态 ffmpeg（单个可执行文件）用不了。
本项目已内置回退：探测到 torchcodec 不可用时，索引改用 ffmpeg 抽帧（每个片段 4 帧）
走图像通道，嵌入维度与选镜效果不受影响。

- 想用原生视频解码（更快、保留时序信息）：`brew install ffmpeg`，
  它的 dylib 会落在 `/opt/homebrew/opt/ffmpeg/lib`（正是 torchcodec 的 rpath），装完重启服务即可。
- 强制指定：环境变量 `AVV_VIDEO_DECODE=0` 走抽帧，`=1` 走原生解码。

## 八、首次启动自动补的初始化

原 Windows 安装脚本会创建 `data/gpu.lock`（1 字节）等前置文件；macOS 上没有安装脚本，
所以服务在第一次需要 GPU 串行锁时会**自动补建**（只创建不存在的文件，不覆盖任何已有文件）。

## 九、已知限制

- **人物轻美颜**需要额外的 `filters` 环境（OpenCV + 人脸检测），macOS 上未安装，界面里开了会提示未安装。
- 存档/重命名用到的平台原子改名：macOS 走 `renameatx_np`，Linux 走 `renameat2`，功能等价。
- 本项目原来的 PowerShell 脚本（`install.ps1` / `doctor.ps1` / `update.ps1` / `launch.vbs`）保留给 Windows，
  macOS 上请使用 `start.command` + `doctor.py`。
