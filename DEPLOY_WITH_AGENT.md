# DEPLOY_WITH_AGENT — 双项目一键部署 / 更新指引

本指引既适合人读，也适合直接发给任何 AI Agent（Antigravity / Claude Code / Codex / Cursor）在另一台电脑上执行。

> 目标结构（同级目录，自动互认，无需改环境变量）：
> ```text
> <workspace>/
> ├── autovvvideo/          # 主工作台（默认 8765 端口）
> └── ai-video-factory/     # 独立工坊（默认 8788 端口；也可被 8765 勾选联动）
> ```

---

## 一、新电脑首次部署（Agent 按顺序执行）

1. **检查环境（不要先改系统变量或覆盖已有数据）**
   - 检查 OS（Windows 10/11 或 macOS）、剩余磁盘（完整部署建议 ≥ 30 GB）、内存、显卡（Windows 查 `nvidia-smi`，macOS 查 Apple Silicon）。
   - 检查 `git`、`node`（建议 20/22 LTS）、`npm` 是否已安装；缺 `git` 或 `node` 先向用户确认。

2. **同级克隆两个仓库**
   - 选择根目录（Windows 建议 `D:\video-studio`，无 D 盘用 `C:\video-studio`；macOS 用 `~/video-studio`）。
   - 若目录已存在，先检查 `git status` 和现有 `workbench.config.json` / `data/` / `models/`，**绝对不要删除或覆盖**。
   - 克隆命令：
     ```bash
     git clone -b feat/factory-integration https://github.com/guoshivi/autovvvideo.git
     git clone https://github.com/guoshivi/ai-video-factory.git
     ```

3. **安装 `autovvvideo`**
   - Windows：在 `autovvvideo/` 运行
     `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1`
     （若需本地 Vox 克隆配音且显卡满足条件，先询问用户是否再跑 `install-vox.ps1`）
   - macOS：按 `docs/DEPLOY-macos.md` 执行。

4. **安装 `ai-video-factory`**
   - 进入 `ai-video-factory/remotion-studio/` 运行：`npm install --no-audit --no-fund`
   - 无需另建 Python 环境（`autovvvideo` 会直接复用自己的 `.runtime/embedding` Python 调桥接脚本、独立工坊和评分器）。
   - 运行 `npx tsc --noEmit` 确认无类型错误。

5. **体检与启动验收**
   - Windows 跑 `doctor.ps1`；macOS 跑 `python3 doctor.py`，报告 WARN/FAIL。
   - 启动 `autovvvideo`（默认 `127.0.0.1:8765`；如需局域网访问，经用户确认后再把 `workbench.config.json` 的 `host` 改为内网 IP）。
   - 可选启动独立工坊（`8788`）：
     ```bash
     <autovvvideo_python> -B ai-video-factory/scripts/studio_server.py --host 127.0.0.1 --port 8788 --ffmpeg-dir <autovvvideo>/tools
     ```
   - HTTP 验收：
     - `GET http://<host>:8765/` → HTTP 200
     - `GET http://<host>:8765/api/factory-status` → `available=true`、`remotion_ready=true`、`score_ready=true`、`styles=20`、`accents=20`
     - `GET http://<host>:8765/api/factory-preview/cyber_hud.jpg` → HTTP 200
     - （如启动了 8788）`GET http://<host>:8788/api/meta` → `styles=20`、`accents=20`、`previews_ready=true`

6. **简洁汇报**
   - 两个仓库路径与分支/commit、doctor 结果、访问网址、以及需要用户自行填写的密钥（如 DeepSeek / 豆包 API Key）。

---

## 二、老电脑更新（Agent 按顺序执行）

1. 检查两个仓库的 `git status`（有未提交业务修改先报告，不强行覆盖），保护好 `workbench.config.json` / `data/` / `models/` / `output/`。
2. 分别执行 `git pull`。仅当 `ai-video-factory/remotion-studio/package-lock.json` 变化或缺少 `node_modules` 时补跑 `npm install --no-audit --no-fund`。
3. 检查 `npx tsc --noEmit` 及 Python 语法。
4. 重启 `8765`（及在用的 `8788`），并重新跑上面的 HTTP 验收。
