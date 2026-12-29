"""Optional composable bridge to `ai-video-factory`.

Every capability is gated by an explicit ProductionSettings checkbox and defaults
to False so `autovvvideo` remains 100% standalone even when `ai-video-factory`
is not installed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

STYLES = (
    # 电影杂志系
    {"id": "editorial", "name": "电影杂志风", "group": "电影杂志"},
    {"id": "vogue_split", "name": "画册双栏", "group": "电影杂志"},
    {"id": "gallery_white", "name": "极简美术馆", "group": "电影杂志"},
    {"id": "noir_cinema", "name": "暗夜胶片", "group": "电影杂志"},
    # 投流快切系
    {"id": "fast_cut", "name": "极速快切", "group": "投流快切"},
    {"id": "flash_impact", "name": "闪屏冲击", "group": "投流快切"},
    {"id": "punch_banner", "name": "强钩子横幅", "group": "投流快切"},
    {"id": "beat_zoom", "name": "鼓点推拉", "group": "投流快切"},
    # 动效转场系
    {"id": "kinetic", "name": "动感转场", "group": "动效转场"},
    {"id": "cyber_hud", "name": "赛博 HUD", "group": "动效转场"},
    {"id": "blueprint_grid", "name": "蓝图工程", "group": "动效转场"},
    {"id": "prism_wipe", "name": "棱镜划屏", "group": "动效转场"},
    # 种草生活系
    {"id": "ugc_polaroid", "name": "小红书拍立得", "group": "种草生活"},
    {"id": "diary_note", "name": "手账笔记", "group": "种草生活"},
    {"id": "warm_cafe", "name": "日系暖咖", "group": "种草生活"},
    {"id": "soft_glass", "name": "毛玻璃轻透", "group": "种草生活"},
    # 商业高定系
    {"id": "luxury_gold", "name": "黑金轻奢", "group": "商业高定"},
    {"id": "bento_spec", "name": "参数 Bento", "group": "商业高定"},
    {"id": "sticker_pop", "name": "波普贴纸", "group": "商业高定"},
    {"id": "price_tag", "name": "大促爆款", "group": "商业高定"},
)
STYLE_IDS = {s["id"] for s in STYLES}

ACCENTS = (
    {"id": "champagne_gold", "name": "香槟暖金", "primary": "#FFE033", "paperBg": "#F4EFE6", "paperAccent": "#9C5B32"},
    {"id": "warm_terracotta", "name": "暖棕杂志", "primary": "#E8C39E", "paperBg": "#F4EFE6", "paperAccent": "#C85A32"},
    {"id": "nordic_cobalt", "name": "硬核蓝图", "primary": "#38BDF8", "paperBg": "#EEF3F8", "paperAccent": "#1D4ED8"},
    {"id": "crimson_vogue", "name": "高定绯红", "primary": "#FF5A36", "paperBg": "#FAF6F1", "paperAccent": "#B91C1C"},
    {"id": "mint_studio", "name": "松弛薄荷", "primary": "#34D399", "paperBg": "#F2F7F4", "paperAccent": "#047857"},
    {"id": "obsidian_gold", "name": "黑金奢品", "primary": "#D4AF37", "paperBg": "#F7F3EA", "paperAccent": "#8B6914"},
    {"id": "cream_latte", "name": "奶油拿铁", "primary": "#F3D9B1", "paperBg": "#F9F4EC", "paperAccent": "#8C6239"},
    {"id": "matcha_zen", "name": "抹茶禅意", "primary": "#A3C962", "paperBg": "#F3F5EC", "paperAccent": "#4A6728"},
    {"id": "sakura_blush", "name": "樱雾粉灰", "primary": "#F9A8D4", "paperBg": "#FCF4F7", "paperAccent": "#BE185D"},
    {"id": "electric_yellow", "name": "电光黄潮牌", "primary": "#FACC15", "paperBg": "#FFFBE6", "paperAccent": "#18181B"},
    {"id": "sunset_coral", "name": "落日珊瑚", "primary": "#FB923C", "paperBg": "#FFF5EE", "paperAccent": "#EA580C"},
    {"id": "deep_burgundy", "name": "勃艮第酒红", "primary": "#FDA4AF", "paperBg": "#FAF2F3", "paperAccent": "#7F1D1D"},
    {"id": "lavender_mist", "name": "雾感薰衣草", "primary": "#C4B5FD", "paperBg": "#F6F3FF", "paperAccent": "#6D28D9"},
    {"id": "arctic_ice", "name": "冰川冷灰", "primary": "#7DD3FC", "paperBg": "#F1F5F9", "paperAccent": "#0369A1"},
    {"id": "forest_pine", "name": "森系松绿", "primary": "#6EE7B7", "paperBg": "#EFF5F2", "paperAccent": "#14532D"},
    {"id": "cyber_neon", "name": "赛博霓虹", "primary": "#22D3EE", "paperBg": "#ECFEFF", "paperAccent": "#C026D3"},
    {"id": "amber_honey", "name": "琥珀蜂蜜", "primary": "#FBBF24", "paperBg": "#FFFBEB", "paperAccent": "#B45309"},
    {"id": "indigo_denim", "name": "复古丹宁", "primary": "#93C5FD", "paperBg": "#F2F5FA", "paperAccent": "#1E3A8A"},
    {"id": "mocha_velvet", "name": "摩卡丝绒", "primary": "#E5C1A1", "paperBg": "#F5F0EB", "paperAccent": "#5C4033"},
    {"id": "promo_scarlet", "name": "大促赤焰", "primary": "#FFE400", "paperBg": "#FFF1F0", "paperAccent": "#DC2626"},
)
ACCENT_IDS = {a["id"] for a in ACCENTS}


def resolve_root(cfg: Any) -> Optional[Path]:
    raw = (getattr(cfg, "factory_root", "") or "").strip()
    if raw:
        p = Path(raw).resolve()
        return p if p.is_dir() else None
    env_raw = (os.environ.get("AI_VIDEO_FACTORY_ROOT") or "").strip()
    if env_raw:
        p = Path(env_raw).resolve()
        return p if p.is_dir() else None
    proj = Path(getattr(cfg, "project_src", ".") or ".").resolve()
    sib = (proj.parent / "ai-video-factory").resolve()
    return sib if sib.is_dir() else None


def resolve_python(cfg: Any) -> str:
    raw = (getattr(cfg, "factory_python", "") or "").strip()
    if raw and Path(raw).is_file():
        return raw
    emb = (getattr(cfg, "embedding_python", "") or "").strip()
    if emb and Path(emb).is_file():
        return emb
    return sys.executable


def status(cfg: Any) -> Dict[str, Any]:
    root = resolve_root(cfg)
    bridge = (root / "scripts" / "bridge_from_autovvvideo.py") if root else None
    studio = (root / "remotion-studio") if root else None
    score = (studio / "scripts" / "score_video.py") if studio else None
    node_bin = shutil.which("node") or shutil.which("node.exe")
    npx_bin = shutil.which("npx.cmd") or shutil.which("npx")
    remotion_ready = bool(
        studio
        and (studio / "node_modules" / "remotion").is_dir()
        and (studio / "src" / "SentenceReel.tsx").is_file()
        and npx_bin
    )
    bridge_ready = bool(bridge and bridge.is_file())
    score_ready = bool(score and score.is_file())
    return {
        "available": bool(root and bridge_ready),
        "root": str(root) if root else "",
        "bridge_ready": bridge_ready,
        "remotion_ready": remotion_ready,
        "score_ready": score_ready,
        "node": node_bin or "",
        "npx": npx_bin or "",
        "python": resolve_python(cfg),
        "styles": list(STYLES),
        "accents": list(ACCENTS),
    }


def has_post_render_flags(settings: Dict[str, Any]) -> bool:
    return bool(
        settings.get("factory_remotion_enabled")
        or settings.get("factory_cover_3x4")
        or settings.get("factory_score_enabled")
    )


def duck_bgm(voice: np.ndarray, music: np.ndarray, sr: int = 24000, floor: float = 0.28) -> np.ndarray:
    """Sidechain-duck BGM using the voice RMS envelope (pure NumPy)."""
    n = len(music)
    if n == 0 or len(voice) == 0:
        return music
    v = np.zeros(n, dtype=np.float64)
    m = min(n, len(voice))
    v[:m] = np.abs(voice[:m])

    win = max(1, int(sr * 0.06))
    kernel = np.ones(win, dtype=np.float64) / win
    env = np.sqrt(np.convolve(v * v, kernel, mode="same") + 1e-12)

    active = np.clip((env - 0.022) / 0.095, 0.0, 1.0)
    rel_win = max(1, int(sr * 0.22))
    rel_k = np.hanning(rel_win * 2 + 1)
    rel_k /= rel_k.sum()
    smooth = np.clip(np.convolve(active, rel_k, mode="same"), 0.0, 1.0)
    gain = 1.0 - (1.0 - floor) * smooth
    return music * gain


def run_post_render(
    cfg: Any,
    job: Dict[str, Any],
    jobdir: Path,
    final_mp4: Path,
    report: Dict[str, Any],
    product_name: str = "",
    cancel: Any = None,
) -> Dict[str, Any]:
    """Invoke `bridge_from_autovvvideo.py` for whichever factory checkboxes are enabled."""
    s = job.get("settings") or {}
    st = status(cfg)
    flags = {
        "remotion": bool(s.get("factory_remotion_enabled")),
        "cover_3x4": bool(s.get("factory_cover_3x4")),
        "ducking": bool(s.get("factory_ducking_enabled")),
        "score": bool(s.get("factory_score_enabled")),
    }
    out_dir = Path(jobdir) / "factory"
    if not st["available"]:
        return {
            "ok": False,
            "flags": flags,
            "style": s.get("factory_style", "editorial"),
            "accent": s.get("factory_accent", "champagne_gold"),
            "outputs": {},
            "errors": {"factory": "未检测到 ai-video-factory 项目目录或桥接脚本（可在 config 中设置 factory_root）"},
        }
    if cancel and cancel():
        return {"ok": False, "flags": flags, "outputs": {}, "errors": {"factory": "已取消"}}

    out_dir.mkdir(parents=True, exist_ok=True)
    # Persist a snapshot that includes resolved voice paths & highlights for the standalone bridge
    snap = {
        "lines": list(job.get("lines") or []),
        "voices": list(job.get("voices") or []),
        "highlights": list(job.get("highlights") or []),
        "settings": dict(s),
        "product_name": product_name or "",
    }
    snap_path = out_dir / "bridge_input.json"
    snap_path.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")

    # Copy job's report.json next to snap only if needed (bridge reads jobdir/report.json)
    ffmpeg_path = (getattr(cfg, "ffmpeg", "") or "").strip()
    ffmpeg_dir = str(Path(ffmpeg_path).resolve().parent) if ffmpeg_path else ""

    cmd = [
        resolve_python(cfg),
        str(Path(st["root"]) / "scripts" / "bridge_from_autovvvideo.py"),
        "--job-dir",
        str(Path(jobdir).resolve()),
        "--video",
        str(Path(final_mp4).resolve()),
        "--out-dir",
        str(out_dir.resolve()),
        "--style",
        str(s.get("factory_style") or "editorial"),
        "--accent",
        str(s.get("factory_accent") or "champagne_gold"),
    ]
    if product_name:
        cmd.extend(["--title", product_name[:24]])
    if ffmpeg_dir:
        cmd.extend(["--ffmpeg-dir", ffmpeg_dir])
    if flags["remotion"]:
        cmd.append("--remotion")
    if flags["cover_3x4"]:
        cmd.append("--cover-3x4")
    if flags["ducking"]:
        cmd.append("--ducking")
    if flags["score"]:
        cmd.append("--score")

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if ffmpeg_dir:
        env["PATH"] = ffmpeg_dir + os.pathsep + env.get("PATH", "")

    timeout = int(getattr(cfg, "max_stage_seconds", 1800) or 1800)
    try:
        res = subprocess.run(
            cmd,
            cwd=st["root"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except Exception as e:
        return {
            "ok": False,
            "flags": flags,
            "style": s.get("factory_style", "editorial"),
            "accent": s.get("factory_accent", "champagne_gold"),
            "outputs": {},
            "errors": {"factory": str(e)},
        }

    receipt_path = out_dir / "bridge_result.json"
    if receipt_path.is_file():
        try:
            data = json.loads(receipt_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    tail = (res.stderr or res.stdout or "")[-800:]
    return {
        "ok": res.returncode == 0,
        "flags": flags,
        "style": s.get("factory_style", "editorial"),
        "accent": s.get("factory_accent", "champagne_gold"),
        "outputs": {},
        "errors": {"factory": tail or f"bridge exited with code {res.returncode}"},
    }


def public_summary(report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    f = (report or {}).get("factory")
    if not isinstance(f, dict):
        return None
    outputs = f.get("outputs") or {}
    out: Dict[str, Any] = {
        "ok": bool(f.get("ok")),
        "style": f.get("style"),
        "accent": f.get("accent"),
        "flags": f.get("flags") or {},
        "errors": f.get("errors") or {},
    }
    if isinstance(outputs.get("video"), dict) and outputs["video"].get("path"):
        out["has_video"] = True
        out["video_bytes"] = outputs["video"].get("bytes")
        out["ducked"] = bool(outputs["video"].get("ducked"))
    if isinstance(outputs.get("cover"), dict) and outputs["cover"].get("path"):
        out["has_cover"] = True
        out["cover_bytes"] = outputs["cover"].get("bytes")
    if isinstance(outputs.get("score"), dict):
        sc = outputs["score"]
        out["score"] = {
            "total_score": sc.get("total_score"),
            "grade": sc.get("grade"),
            "dimensions": sc.get("dimensions"),
            "strengths": sc.get("strengths"),
            "weaknesses": sc.get("weaknesses"),
        }
    return out


def resolve_media(report: Dict[str, Any], kind: str) -> Tuple[Path, str]:
    f = (report or {}).get("factory")
    if not isinstance(f, dict):
        raise KeyError("无工坊附加产物")
    outputs = f.get("outputs") or {}
    if kind == "video":
        meta = outputs.get("video") or {}
        ctype = "video/mp4"
    elif kind == "cover":
        meta = outputs.get("cover") or {}
        ctype = "image/png"
    elif kind == "score":
        meta = outputs.get("score") or {}
        ctype = "application/json; charset=utf-8"
    else:
        raise KeyError("未知工坊产物类型")
    p_raw = meta.get("path")
    if not p_raw:
        raise FileNotFoundError("该产物未生成")
    p = Path(p_raw).resolve()
    if not p.is_file():
        raise FileNotFoundError("产物文件已不存在")
    return p, ctype
