# autovvvideo

**本地视频出片工作台**：把一批素材视频 + 一段口播文案，自动做成一条竖屏带货短视频。

流程：**按文案语义选镜 → AI 配音 → 逐句字幕 → BGM 混音 → 导出 1080×1920 成片**。
画面理解、配音、剪辑全部在本机运行，素材与成片只存在本机，不上传。

> 这不是"一句话从零生成画面"的工具。它需要你**自备素材视频**（产品实拍、场景素材），
> 它做的事是"把已有素材按文案节奏自动剪成片子"。

---

## 机器要求

| 项 | Windows | macOS |
|---|---|---|
| 系统 | Windows 10 / 11 64 位 | macOS 13+（Apple Silicon 或 Intel） |
| 加速 | NVIDIA（CUDA + BF16），驱动建议 580 以上 | Apple MPS（无 MPS 自动退 CPU） |
| 磁盘 | 预留 ≥ 30 GB（环境 + 模型约 10–15 GB） | 同左（VoxCPM2 4.6 GB 也在这里） |
| 内存 | 32 GB 以上推荐 | 16 GB 可跑，32 GB 更稳 |

> **macOS 已经跑通**：索引/渲染/字幕/导出全部走 MPS 或 CPU，不需要 NVIDIA 显卡。
> 安装细节见 **[docs/DEPLOY-macos.md](docs/DEPLOY-macos.md)**；Windows 见 [docs/DEPLOY.md](docs/DEPLOY.md)。

## 快速开始

**macOS**

```bash
./start.command          # 或在 Finder 里双击；就绪后自动打开浏览器
python3 doctor.py        # 体检（PASS / WARN / FAIL）
```

> macOS 上没有共享库版 FFmpeg 时（`brew install ffmpeg` 之前），索引会自动改用
> ffmpeg 抽帧走图像通道，效果一致；细节见 [docs/DEPLOY-macos.md](docs/DEPLOY-macos.md#七视频解码macos-特有)。

**Windows**

1. 双击桌面 **autovvvideo** 图标（无终端窗口，自动开服务 + 独立应用窗口）
2. ①选择素材文件夹 → 建索引；②写文案（或点 **✨AI 生成**）；③点「开始出片」
3. 成片出现在「结果」区，可播放、下载

**首次安装建议交给 AI 助手执行**：安装、下载、校验、体检脚本都准备好了。

## AI 文案（可选）

- 打开「✨ AI 生成」面板 → 底部「AI 接口设置」，先选**服务商**，地址和模型会自动填好：
  - **DeepSeek**（默认）：`https://api.deepseek.com` / `deepseek-chat`
  - **豆包 · 火山方舟**：`https://ark.cn-beijing.volces.com/api/v3`，模型填控制台里的模型 ID
    （如 `doubao-seed-2-1-pro-260915`、`doubao-seed-2-1-lite-260915`），或推理接入点 ID（`ep-` 开头）。
    注意：方舟账号要先在控制台 **开通管理** 里开通该模型，否则会报 `ModelNotOpen`
  - **自定义**：任何 OpenAI 兼容服务，自己填地址与模型
- 密钥只保存在本机 `data/ai-config.json`（权限 600、不进仓库、不回显）；使用 AI 时，
  文案与产品信息会发送给你所填写的服务商

## 配音方式：Vox（本地）/ 豆包（云端）

配音下拉里二选一，界面分开记住各自的音色：

**Vox（默认，本地跑）**
- 自然分享女声、清晰活力女声、沉稳成熟男声、温暖叙事女声；也可把音频丢进克隆文件夹扩展音色。先试听，再决定是否出片。
- 首次使用一个音色时会准备本地参考样音，后续复用它，避免每句话换音色。
- 仅更新代码不会下载 Vox 模型。请**先退出工作台**，再安装 Vox（独立环境）：

```powershell
# Windows
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-vox.ps1
```

```bash
# macOS：环境已装好时只需确认模型在位
python3 -c "import json;print(json.load(open('workbench.config.json'))['voxcpm_model'])"
python3 doctor.py    # 会检查 VoxCPM2 模型与 voxcpm 版本
```

**豆包（云端，火山引擎语音合成大模型）**
- 选「豆包（云端）」→ 点「豆包设置」→ 填 **API Key**（新版控制台）或 **AppID + Access Token**（旧版控制台）→ 选音色 → 保存。
- 内置 7 个 2.0 中文音色（Vivi / 小何 / 知性灿灿 / 清新女声 / 云舟 / 小天 / 儒雅青年）；控制台里别的 speaker ID 也能直接填进「自定义音色 ID」。
- 2.0 音色要用 `seed-tts-2.0`；1.0 音色改选 `seed-tts-1.0`。音色与资源版本不匹配时接口不会返回音频。
- 密钥只存在本机 `data/doubao-tts.json`（权限 600），不写进出片审计目录；云端 worker 读完即删。按字符计费，费用在火山引擎账户里结算。

Vox 使用单独的 `.runtime/vox` 环境，模型从固定官方快照下载并校验；不覆盖 `.runtime/embedding`。安装检查不等于声音效果验收，仍须在目标机生成真实试听与一条成片。

## 目录结构

```
workbench/          服务端代码（HTTP 服务、任务队列、渲染、索引、AI 文案）
static/             网页界面
reference/          素材理解 / 字幕绘制等核心模块
start.command       macOS 启动入口（双击即可，等价于 launch.vbs）
launcher.pyw        桌面启动器（Windows 用 Edge/Chrome --app，macOS 用默认浏览器）
doctor.py           跨平台体检（环境/模型/FFmpeg/AAC/字体/设备）
install.ps1         安装（下载→校验→两套独立环境→模型→桌面图标）   [Windows]
install-vox.ps1     可选 Vox 配音安装（独立环境，不覆盖 Qwen）      [Windows]
doctor.ps1          体检（Windows 版）                              [Windows]
update.ps1          更新源码（保留配置/数据/模型）                   [Windows]
launch.vbs          无窗口启动器（桌面图标用）                       [Windows]
deploy/             依赖清单（含官方下载地址与校验值）、体检与发布检查脚本
docs/               DEPLOY.md（Windows）· DEPLOY-macos.md（macOS）· SECURITY.md · THIRD_PARTY_NOTICES.md
config.example.json 配置模板（macOS 路径；Windows 见 config/workbench.config.json.example 历史版本）
```

素材、模型、工具、环境、成片全部落在本目录（`.gitignore` 已排除，不会进仓库）。

## 更新

```bash
# macOS（只换源码，不动配置/数据/模型）
git pull

# Windows
powershell -ExecutionPolicy Bypass -File .\update.ps1
```

## 与 `ai-video-factory` 联动（可选）

本工作台可完全独立运行，也支持通过右侧 **「工坊」** Tab 按需勾选联动 [guoshivi/ai-video-factory](https://github.com/guoshivi/ai-video-factory)（自动探测同级 `../ai-video-factory`，也可在 `workbench.config.json` 指定 `factory_root` / `factory_python`）：

- **人声侧链闪避混音**：纯 NumPy 实现，说话自动压低 BGM（可脱离 `ai-video-factory` 独立勾选）。
- **Remotion 高级渲染版**：复用本机语义选镜与 Vox / 豆包配音，额外渲染 **20 套视觉风格 × 20 套商业配色**（400 种组合，支持色卡点击与随机搭配）转场成片。
- **生成 3:4 高点击封面**：额外输出 `1242×1660` PNG 封面。
- **6 维度自动打分**：调用 `score_video.py` 生成 100 分制质检报告 JSON。

所有开关默认关闭，不勾选时 100% 走原生 FFmpeg 管线；附加产物挂载在 `report['factory']` 下并通过 `/api/factory-media/<job_id>/<video|cover|score>` 提供访问。

## 安全与网络

- 服务默认只监听 `127.0.0.1`（本机）。**不要直接暴露到公网**。
- 局域网共享使用前请先读 `docs/SECURITY.md`。
- AI 密钥只存本机；AI 请求的只有文案文本，不含素材和成片。

## 授权与第三方

- 本仓库源码公开可见，**版权归作者所有**。你朋友公司使用已获作者许可；
  如需其他再分发或商用授权，请先联系作者。
- 安装时从官方来源下载的 FFmpeg / fdkaac / 模型等各有自己的许可证与注意
  （FFmpeg 为 GPL 构建；AAC 编码器不含专利授权；模型为 Apache-2.0 等），
  详见 `docs/THIRD_PARTY_NOTICES.md`。仓库本身不分发任何二进制或模型权重。
