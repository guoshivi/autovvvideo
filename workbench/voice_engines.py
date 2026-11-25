"""Small, explicit voice-engine boundary shared by jobs and previews.

The module intentionally contains no model imports.  That keeps the Mac
workbench importable without CUDA, while making the selected engine a required
part of every immutable request.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import uuid
from pathlib import Path


VOICE_ENGINES = {"vox", "doubao"}
QWEN_SPEAKERS = {"Serena", "Vivian", "Uncle_Fu", "Ryan", "Aiden", "Ono_Anna", "Sohee", "Eric", "Dylan"}

# 豆包语音合成（火山引擎）云端音色：id 直接就是 API 的 speaker 参数。
# 全部是「豆包语音合成模型 2.0」音色（*_uranus_bigtts），对应 X-Api-Resource-Id: seed-tts-2.0。
# 计费按账号授权，个别音色若账号未授权会报 45000001/45000030，换回已用过的音色即可。
# 单价：超自然大模型音色（本表全部）按官方梯度 6.5→4.9 元/万字符。
DOUBAO_PRESETS = {
    # 女声
    "zh_female_vv_uranus_bigtts": {"label": "Vivi · 自然女声（默认）", "gender": "female"},
    "zh_female_xiaohe_uranus_bigtts": {"label": "小何 · 亲和女声", "gender": "female"},
    "zh_female_cancan_uranus_bigtts": {"label": "知性灿灿 · 女声", "gender": "female"},
    "zh_female_qingxinnvsheng_uranus_bigtts": {"label": "清新女声", "gender": "female"},
    "zh_female_shuangkuaisisi_uranus_bigtts": {"label": "爽快思思 · 快节奏女声", "gender": "female"},
    "zh_female_linjianvhai_uranus_bigtts": {"label": "邻家女孩 · 年轻女声", "gender": "female"},
    "zh_female_gaolengyujie_uranus_bigtts": {"label": "高冷御姐 · 女声", "gender": "female"},
    "zh_female_meilinvyou_uranus_bigtts": {"label": "魅力女友 · 甜美女声", "gender": "female"},
    "zh_female_tianmeitaozi_uranus_bigtts": {"label": "甜美淘子 · 活泼女声", "gender": "female"},
    "zh_female_xiaoxue_uranus_bigtts": {"label": "儿童绘本 · 童话女声", "gender": "female"},
    "zh_female_yingyujiaoxue_uranus_bigtts": {"label": "Tina老师 · 中英双语教学", "gender": "female"},
    # 男声
    "zh_male_m191_uranus_bigtts": {"label": "云舟 · 沉稳男声", "gender": "male"},
    "zh_male_taocheng_uranus_bigtts": {"label": "小天 · 青年男声", "gender": "male"},
    "zh_male_ruyaqingnian_uranus_bigtts": {"label": "儒雅青年 · 男声", "gender": "male"},
    "zh_male_liufei_uranus_bigtts": {"label": "刘飞 · 表现力男声", "gender": "male"},
    "zh_male_qingcang_uranus_bigtts": {"label": "擎苍 · 大气解说男声", "gender": "male"},
    "zh_male_aojiaobazong_uranus_bigtts": {"label": "傲娇霸总 · 男声", "gender": "male"},
    "zh_male_shaonianzixin_uranus_bigtts": {"label": "少年梓辛 · 少年音", "gender": "male"},
    "zh_male_yuanboxiaoshu_uranus_bigtts": {"label": "渊博小叔 · 讲解男声", "gender": "male"},
    "zh_male_dayi_uranus_bigtts": {"label": "大壹 · 男声", "gender": "male"},
    "zh_male_naiqimengwa_uranus_bigtts": {"label": "奶气萌娃 · 童声", "gender": "male"},
}
DOUBAO_VOICE_RE = re.compile(r"^[A-Za-z0-9_\-]{3,80}$")
DOUBAO_RESOURCES = {"seed-tts-2.0", "seed-tts-1.0", "seed-icl-2.0", "seed-icl-1.0"}
VOX_PROMPT_PHRASE = "大家好，今天和你分享一个实用的小发现。"
VOX_PRESETS = {
    "natural_female": {
        "label": "自然分享女声",
        "description": "自然分享女声：像熟人聊天，轻松、亲近，适合日常种草。",
        "anchor": "大家好，今天用很轻松的方式，和你分享一个实用的小发现。",
        "seed": 4101,
    },
    "bright_female": {
        "label": "清晰活力女声",
        "description": "清晰活力女声：明快有精神但不喊叫，适合卖点介绍。",
        "anchor": "这个小细节很值得注意，清楚看一遍，你马上就能用起来。",
        "seed": 4102,
    },
    "calm_male": {
        "label": "沉稳成熟男声",
        "description": "沉稳成熟男声：语气平稳、可靠，适合说明和测评。",
        "anchor": "先把重点说清楚，再看它在真实使用里能解决什么问题。",
        "seed": 4103,
    },
    "story_female": {
        "label": "温暖叙事女声",
        "description": "温暖叙事女声：柔和有画面感，适合故事和生活方式内容。",
        "anchor": "慢一点听，你会发现这个平常的小场景，也有自己的温度。",
        "seed": 4104,
    },
}


class VoiceEngineError(ValueError):
    pass


def validate_engine(value: object) -> str:
    if not isinstance(value, str) or value not in VOICE_ENGINES:
        raise VoiceEngineError("配音引擎支持 Vox（本地）或 豆包（云端·火山引擎）")
    return value


def validate_doubao_voice(value: object) -> str:
    """内置 2.0 音色，或用户在控制台音色库复制的 speaker ID。"""
    if not isinstance(value, str):
        raise VoiceEngineError("豆包音色无效：请选内置音色，或填控制台音色库里的 speaker ID")
    v = value.strip()
    if v in DOUBAO_PRESETS:
        return v
    if not DOUBAO_VOICE_RE.match(v):
        raise VoiceEngineError("豆包音色 ID 只能由字母、数字、下划线和短横线组成（3–80 位）")
    return v


CLONE_VOICE_EXTS = (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac")


def is_clone_voice_id(value: object) -> bool:
    """Whether a name may identify a dropped clone voice (file-stem rules)."""
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 80:
        return False
    if value in (".", "..") or value.startswith(".") or value[-1] in (" ", "."):
        return False
    if any(c in value for c in '\\/:*?"<>|') or any(ord(c) < 32 for c in value):
        return False
    return True


def _clone_files(clone_dir) -> dict:
    d = Path(clone_dir); found = {}
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return found
    for name in names:
        try:
            st = (d / name).lstat()
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400 or not stat.S_ISREG(st.st_mode):
            continue
        stem, ext = os.path.splitext(name); ext = ext.lower()
        if ext not in CLONE_VOICE_EXTS or not is_clone_voice_id(stem) or stem in VOX_PRESETS:
            continue
        prio = CLONE_VOICE_EXTS.index(ext)
        if stem not in found or prio < found[stem][0]:
            found[stem] = (prio, name, int(st.st_size))
    return found


def list_clone_voices(clone_dir) -> list:
    """Dropped clone voices as [{id,label,file,bytes}]; shadow files of built-in names are skipped."""
    return [{"id": stem, "label": stem, "file": row[1], "bytes": row[2]}
            for stem, row in sorted(_clone_files(clone_dir).items(), key=lambda kv: kv[0].casefold())]


def resolve_clone_voice(clone_dir, voice_id):
    """Path of the dropped audio for a clone id, or None (built-ins never match)."""
    if clone_dir is None or not is_clone_voice_id(voice_id) or voice_id in VOX_PRESETS:
        return None
    row = _clone_files(clone_dir).get(voice_id)
    return (Path(clone_dir) / row[1]) if row else None


def validate_vox_voice(value: object, clone_dir=None) -> str:
    if isinstance(value, str) and value in VOX_PRESETS:
        return value
    if clone_dir is not None and isinstance(value, str) and resolve_clone_voice(clone_dir, value) is not None:
        return value
    raise VoiceEngineError("Vox 声音不可用：请选内置声音，或把音频放进克隆文件夹后刷新列表")


def preset(voice: object) -> dict:
    voice = validate_vox_voice(voice)
    return dict(VOX_PRESETS[voice])


def _reject_link(path: Path, allow_final_link: bool = False) -> Path:
    """拒绝符号链接与 Windows 重解析点，防止配置把人指向别的目录树。

    POSIX 虚拟环境的 ``bin/python`` 本身就是指向解释器的符号链接（uv / venv 都这样），
    而 Windows 的 ``Scripts\\python.exe`` 是真文件；因此解释器允许最后一跳是链接，
    但父目录仍逐级校验，且链接必须真的落到一个普通文件上。
    """
    p = path.absolute()
    for item in (p, *p.parents):
        try:
            st = item.lstat()
        except FileNotFoundError:
            continue
        if getattr(st, "st_file_attributes", 0) & 0x400:
            raise VoiceEngineError("配音目录不能使用符号链接或重解析点")
        if stat.S_ISLNK(st.st_mode):
            if allow_final_link and item == p and p.resolve().is_file():
                continue
            raise VoiceEngineError("配音目录不能使用符号链接或重解析点")
    return p


def require_vox_config(cfg) -> tuple[Path, Path, Path]:
    """Fail before enqueue/preview if the optional environment is absent."""
    py = str(getattr(cfg, "voxcpm_python", "") or "").strip()
    model = str(getattr(cfg, "voxcpm_model", "") or "").strip()
    cache = str(getattr(cfg, "voxcpm_cache", "") or "").strip()
    if not py or not Path(py).is_file():
        raise VoiceEngineError("Vox 试用环境未安装，请先运行可选的 install-vox.ps1")
    if not model or not Path(model).is_dir():
        raise VoiceEngineError("Vox 模型未就绪，请先运行可选的 install-vox.ps1")
    if not cache:
        raise VoiceEngineError("Vox 缓存目录未配置，请联系管理员完成试用配置")
    _reject_link(Path(py), allow_final_link=True); _reject_link(Path(model)); cache_path = _reject_link(Path(cache))
    return Path(py), Path(model), cache_path


DOUBAO_DEFAULT_ENDPOINT = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"
DOUBAO_DEFAULT_RESOURCE = "seed-tts-2.0"
DOUBAO_DEFAULT_VOICE = "zh_female_vv_uranus_bigtts"


def doubao_settings(cfg, overrides=None) -> dict:
    """合并配置文件与页面覆盖层（data/doubao-tts.json）后的豆包设置。

    覆写层里空字符串表示「用户清除了这个值」，因此用 ``in`` 判断而不是真值。
    """
    ov = overrides if isinstance(overrides, dict) else {}

    def pick(name, default=""):
        if name in ov:
            raw = ov.get(name)
        else:
            raw = getattr(cfg, name, None)
        text = str(raw if raw is not None else "").strip()
        return text or default

    return {
        "endpoint": pick("doubao_tts_endpoint", DOUBAO_DEFAULT_ENDPOINT),
        "api_key": pick("doubao_tts_api_key"),
        "app_id": pick("doubao_tts_app_id"),
        "access_key": pick("doubao_tts_access_key"),
        "resource_id": pick("doubao_tts_resource_id", DOUBAO_DEFAULT_RESOURCE),
        "voice": pick("doubao_tts_voice", DOUBAO_DEFAULT_VOICE),
    }


def check_doubao_endpoint(value: str) -> str:
    from urllib.parse import urlsplit

    raw = str(value or "").strip()
    try:
        u = urlsplit(raw)
    except ValueError:
        raise VoiceEngineError("豆包接口地址无效") from None
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise VoiceEngineError("豆包接口地址无效：只填 https:// 开头的服务地址，不要带参数")
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme != "https" and not local:
        raise VoiceEngineError("豆包接口地址必须是 HTTPS（本机地址除外）")
    return raw


def require_doubao_config(cfg, overrides=None) -> dict:
    """云端配音只需要凭证与音色，缺任何一项都提前失败，避免排到队列里才报错。"""
    s = doubao_settings(cfg, overrides)
    check_doubao_endpoint(s["endpoint"])
    if not (s["api_key"] or (s["app_id"] and s["access_key"])):
        raise VoiceEngineError(
            "豆包配音还没配密钥：在「配音」里点「豆包设置」，填 API Key，"
            "或填旧版控制台的 AppID + Access Token"
        )
    if s["resource_id"] not in DOUBAO_RESOURCES:
        raise VoiceEngineError("豆包资源版本无效：应为 seed-tts-2.0 / seed-tts-1.0 / seed-icl-2.0 / seed-icl-1.0")
    s["voice"] = validate_doubao_voice(s["voice"])
    return s


def require_qwen_config(cfg) -> tuple[Path, Path]:
    """Qwen 配音已从本机卸载，这里只用于给历史任务一个明确的失败原因。"""
    py = str(getattr(cfg, "tts_python", "") or "").strip()
    model = str(getattr(cfg, "tts_model", "") or "").strip()
    if not py or not Path(py).is_file():
        raise VoiceEngineError("Qwen 配音环境已下线，请把配音引擎改为 Vox")
    if not model or not Path(model).is_dir():
        raise VoiceEngineError("Qwen 配音模型已删除，请把配音引擎改为 Vox")
    _reject_link(Path(py), allow_final_link=True); _reject_link(Path(model))
    return Path(py), Path(model)


def validate_preview_payload(body: object, clone_dir=None) -> dict:
    if not isinstance(body, dict):
        raise VoiceEngineError("预览请求格式无效")
    if set(body) - {"engine", "voice", "text", "speed"}:
        raise VoiceEngineError("预览请求只支持引擎、声音、文字和语速")
    engine = validate_engine(body.get("engine", "vox"))
    voice = body.get("voice", "natural_female" if engine == "vox" else DOUBAO_DEFAULT_VOICE)
    if engine == "vox":
        voice = validate_vox_voice(voice, clone_dir)
    else:
        voice = validate_doubao_voice(voice)
    text = body.get("text", "")
    if not isinstance(text, str):
        raise VoiceEngineError("预览文字无效")
    text = " ".join(text.split()).strip()
    if not text:
        text = "这是当前配音的试听片段，确认声音后再开始出片。"
    if len(text) > 240:
        text = text[:240]
    speed = body.get("speed", 1.0)
    if type(speed) not in (int, float) or not 0.85 <= float(speed) <= 1.5:
        raise VoiceEngineError("语速需在 0.85–1.5 之间")
    return {"engine": engine, "voice": voice, "text": text, "speed": float(speed)}


def anchor_metadata(voice: str, model: str, wav: Path, *, seed: int, description: str) -> dict:
    return {
        "engine": "vox", "preset": validate_vox_voice(voice), "model": str(model),
        "model_revision": "32279effe8c19989596f05d353d1447f51d9e915",
        "seed": int(seed), "description": str(description),
        "anchor_sha256": hashlib.sha256(wav.read_bytes()).hexdigest(),
    }


def prompt_metadata(voice: str, model: str, wav: Path, *, seed: int,
                    phrase: str, source_sha256: str, kind: str) -> dict:
    """Metadata for the fixed Vox prompt pair.

    Keep this parallel to :func:`anchor_metadata` so cache identity remains
    explicit and reviewable.  ``source_sha256`` identifies the reference WAV
    that was actually passed to the SDK when this prompt was generated.
    """
    if kind not in {"preset", "clone"}:
        raise VoiceEngineError("Vox 提示缓存音色类型无效")
    return {
        "engine": "vox", "preset": str(voice), "model": str(Path(model).absolute()),
        "model_revision": "32279effe8c19989596f05d353d1447f51d9e915",
        "kind": kind, "seed": int(seed), "phrase": str(phrase),
        "source_sha256": str(source_sha256),
        "prompt_sha256": hashlib.sha256(Path(wav).read_bytes()).hexdigest(),
    }


def opaque_preview_id() -> str:
    return uuid.uuid4().hex
