"""Optional composable bridge to `ai-video-factory`.

Every capability is gated by an explicit ProductionSettings checkbox and defaults
to False so `autovvvideo` remains 100% standalone even when `ai-video-factory`
is not installed.
"""

from __future__ import annotations

import datetime
import json
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
STYLE_NAME = {s["id"]: s["name"] for s in STYLES}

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
ACCENT_NAME = {a["id"]: a["name"] for a in ACCENTS}


def pick_combo(
    settings: Dict[str, Any],
    seed_hint: str = "",
    recent: Optional[List[Tuple[str, str]]] = None,
) -> Tuple[str, str, bool]:
    """Pick (style_id, accent_id, was_randomized), avoiding recent combos when random."""
    auto_all = bool(settings.get("factory_auto_random"))
    req_style = str(settings.get("factory_style") or "editorial")
    req_accent = str(settings.get("factory_accent") or "champagne_gold")
    rand_style = auto_all or req_style == "auto"
    rand_accent = auto_all or req_accent == "auto"

    if not rand_style and not rand_accent:
        return req_style, req_accent, False

    rng = random.Random(seed_hint) if seed_hint else random.Random()
    recent_pairs = set(recent or [])
    recent_styles = {s for s, _ in (recent or [])[-8:]}
    recent_accents = {a for _, a in (recent or [])[-8:]}

    style_pool = [s["id"] for s in STYLES]
    accent_pool = [a["id"] for a in ACCENTS]

    if rand_style:
        fresh_styles = [x for x in style_pool if x not in recent_styles]
        chosen_style = rng.choice(fresh_styles or style_pool)
    else:
        chosen_style = req_style

    if rand_accent:
        fresh_accents = [x for x in accent_pool if x not in recent_accents and (chosen_style, x) not in recent_pairs]
        chosen_accent = rng.choice(fresh_accents or [x for x in accent_pool if (chosen_style, x) not in recent_pairs] or accent_pool)
    else:
        chosen_accent = req_accent

    return chosen_style, chosen_accent, True


def _safe_seg(text: str, fallback: str = "video") -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", (text or "").strip()).strip(". ")
    return (s[:40] or fallback)


def _export_custom_copy(
    out_dir_raw: str,
    product_name: str,
    job_id: str,
    style: str,
    accent: str,
    outputs: Dict[str, Any],
) -> Dict[str, str]:
    raw = (out_dir_raw or "").strip()
    if not raw:
        return {}
    day = datetime.datetime.now().strftime("%Y-%m-%d")
    dest_dir = Path(raw) / _safe_seg(product_name, "默认商品") / day
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_seg(product_name, 'video')}_{style}_{accent}_{job_id[:6]}"
    exported: Dict[str, str] = {}
    for key, ext in (("video", ".mp4"), ("cover", ".png"), ("score", ".json")):
        meta = outputs.get(key)
        if not isinstance(meta, dict) or not meta.get("path"):
            continue
        src = Path(meta["path"])
        if not src.is_file():
            continue
        dst = dest_dir / f"{stem}{ext}"
        shutil.copy2(src, dst)
        exported[key] = str(dst)
    return exported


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
        or settings.get("factory_trim_silence")
        or settings.get("factory_smart_shots")
        or settings.get("factory_jianying_draft")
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
    job_id: str = "",
    recent_combos: Optional[List[Tuple[str, str]]] = None,
) -> Dict[str, Any]:
    """Invoke `bridge_from_autovvvideo.py` for whichever factory checkboxes are enabled."""
    s = job.get("settings") or {}
    st = status(cfg)
    flags = {
        "remotion": bool(s.get("factory_remotion_enabled")),
        "cover_3x4": bool(s.get("factory_cover_3x4")),
        "ducking": bool(s.get("factory_ducking_enabled")),
        "score": bool(s.get("factory_score_enabled")),
        "trim_silence": bool(s.get("factory_trim_silence")),
        "smart_shots": bool(s.get("factory_smart_shots")),
        "jianying_draft": bool(s.get("factory_jianying_draft")),
        "auto_random": bool(s.get("factory_auto_random")),
    }
    seed_hint = f"{job_id}|{job.get('variant', 0)}|{job.get('selection_rank', 0)}"
    chosen_style, chosen_accent, randomized = pick_combo(s, seed_hint=seed_hint, recent=recent_combos)
    out_dir = Path(jobdir) / "factory"
    if not st["available"]:
        return {
            "ok": False,
            "flags": flags,
            "style": chosen_style,
            "accent": chosen_accent,
            "style_name": STYLE_NAME.get(chosen_style, chosen_style),
            "accent_name": ACCENT_NAME.get(chosen_accent, chosen_accent),
            "randomized": randomized,
            "outputs": {},
            "errors": {"factory": "未检测到 ai-video-factory 项目目录或桥接脚本（可在 config 中设置 factory_root）"},
        }
    if cancel and cancel():
        return {"ok": False, "flags": flags, "outputs": {}, "errors": {"factory": "已取消"}}

    out_dir.mkdir(parents=True, exist_ok=True)
    custom_title = str(s.get("factory_title") or "").strip()
    custom_brand = str(s.get("factory_brand_tag") or "").strip() or "实拍精选"
    ducking_floor = max(0.05, min(0.90, float(s.get("factory_ducking_floor", 0.28) or 0.28)))
    transition_frames = max(0, min(18, int(s.get("factory_transition_frames", 8) if s.get("factory_transition_frames") is not None else 8)))
    concurrency = max(1, min(8, int(s.get("factory_concurrency", 4) or 4)))

    snap = {
        "lines": list(job.get("lines") or []),
        "voices": list(job.get("voices") or []),
        "highlights": list(job.get("highlights") or []),
        "settings": dict(s),
        "product_name": custom_title or product_name or "",
    }
    snap_path = out_dir / "bridge_input.json"
    snap_path.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")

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
        "--template",
        str(s.get("factory_template") or "sentence"),
        "--style",
        chosen_style,
        "--accent",
        chosen_accent,
        "--brand-tag",
        custom_brand[:24],
        "--transition-frames",
        str(transition_frames),
        "--ducking-floor",
        f"{ducking_floor:.2f}",
        "--concurrency",
        str(concurrency),
    ]
    title_val = (custom_title or product_name or "").strip()
    if title_val:
        cmd.extend(["--title", title_val[:24]])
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
    if flags["trim_silence"]:
        cmd.append("--trim-silence")
    if flags["smart_shots"]:
        cmd.append("--smart-shots")
    if flags["jianying_draft"]:
        cmd.append("--jianying-draft")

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
            "style": chosen_style,
            "accent": chosen_accent,
            "style_name": STYLE_NAME.get(chosen_style, chosen_style),
            "accent_name": ACCENT_NAME.get(chosen_accent, chosen_accent),
            "randomized": randomized,
            "outputs": {},
            "errors": {"factory": str(e)},
        }

    receipt_path = out_dir / "bridge_result.json"
    if receipt_path.is_file():
        try:
            data = json.loads(receipt_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["style"] = data.get("style") or chosen_style
                data["accent"] = data.get("accent") or chosen_accent
                data["style_name"] = STYLE_NAME.get(data["style"], data["style"])
                data["accent_name"] = ACCENT_NAME.get(data["accent"], data["accent"])
                data["randomized"] = randomized
                # Optional copy to user-configured custom output directory
                custom_out = str(s.get("factory_output_dir") or "").strip()
                if custom_out:
                    try:
                        data["exported_paths"] = _export_custom_copy(
                            custom_out, product_name, job_id or Path(jobdir).name,
                            data["style"], data["accent"], data.get("outputs") or {},
                        )
                    except Exception as ex:
                        data.setdefault("errors", {})["export_dir"] = str(ex)
                return data
        except Exception:
            pass
    tail = (res.stderr or res.stdout or "")[-800:]
    return {
        "ok": res.returncode == 0,
        "flags": flags,
        "style": chosen_style,
        "accent": chosen_accent,
        "style_name": STYLE_NAME.get(chosen_style, chosen_style),
        "accent_name": ACCENT_NAME.get(chosen_accent, chosen_accent),
        "randomized": randomized,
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
        "style_name": f.get("style_name") or STYLE_NAME.get(str(f.get("style") or ""), f.get("style")),
        "accent_name": f.get("accent_name") or ACCENT_NAME.get(str(f.get("accent") or ""), f.get("accent")),
        "randomized": bool(f.get("randomized")),
        "exported_paths": f.get("exported_paths") or {},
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
    if isinstance(outputs.get("jianying"), dict) and outputs["jianying"].get("path"):
        out["has_jianying"] = True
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
    elif kind == "jianying":
        meta = outputs.get("jianying") or {}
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
