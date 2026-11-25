"""豆包（火山引擎）云端配音适配器。

一句话一次 HTTPS 请求，走「单向流式语音合成(HTTP)」v3 接口：
``POST https://openspeech.bytedance.com/api/v3/tts/unidirectional``，
响应是按行返回的 JSON，音频在 ``data`` 字段（base64 片段）。

落地格式与本地 Vox 完全一致：24kHz / 单声道 / PCM16 WAV，并复用同一套
响度归一化与首尾静音裁剪，保证两种引擎在同一条片子里音量观感一致。

密钥不写进 voice-request.json：service 会把它单独写进工作目录下的
``.doubao-secret.json``（0600），本进程读完立即删除，避免密钥留在出片
审计目录里。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import traceback
import uuid
import wave
from pathlib import Path

from .pacing import trim_wav_breath, trim_wav_edges
from .tts_worker import _normalize_loudness, apply_speed_wav
from .voice_engines import (DOUBAO_DEFAULT_ENDPOINT, DOUBAO_DEFAULT_RESOURCE,
                            DOUBAO_DEFAULT_VOICE, VoiceEngineError,
                            check_doubao_endpoint, validate_doubao_voice)

HTTP_TIMEOUT = 180
MAX_LINE_CHARS = 2000
SECRET_NAME = ".doubao-secret.json"


def _load_secret(workdir: Path, request: dict) -> dict:
    """读取 service 写入的密钥文件，读到立即删除（无论成功与否）。"""
    raw = request.get("doubao_secret_file") or ""
    path = Path(raw) if raw else Path(workdir) / SECRET_NAME
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return {}
    except Exception as exc:
        raise VoiceEngineError("豆包密钥文件损坏，请在「豆包设置」里重新保存一次") from exc
    finally:
        try:
            path.unlink()
        except OSError:
            pass
    if not isinstance(data, dict):
        raise VoiceEngineError("豆包密钥文件损坏，请在「豆包设置」里重新保存一次")
    return data


def _resolve_settings(request: dict, secret: dict) -> dict:
    base = {
        "endpoint": DOUBAO_DEFAULT_ENDPOINT,
        "api_key": "",
        "app_id": "",
        "access_key": "",
        "resource_id": DOUBAO_DEFAULT_RESOURCE,
        "voice": DOUBAO_DEFAULT_VOICE,
    }
    for key in ("endpoint", "api_key", "app_id", "access_key", "resource_id", "voice"):
        value = secret.get(key)
        if isinstance(value, str) and value.strip():
            base[key] = value.strip()
    if isinstance(request.get("resource_id"), str) and request["resource_id"].strip():
        base["resource_id"] = request["resource_id"].strip()
    endpoint = request.get("endpoint")
    base["endpoint"] = check_doubao_endpoint(endpoint or base["endpoint"])
    if not (base["api_key"] or (base["app_id"] and base["access_key"])):
        raise VoiceEngineError(
            "豆包配音还没配密钥：在「配音」里点「豆包设置」，填 API Key，"
            "或填旧版控制台的 AppID + Access Token"
        )
    return base


def _headers(settings: dict, request_id: str) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Accept": "*/*",
        "X-Api-Resource-Id": settings["resource_id"],
        "X-Api-Request-Id": request_id,
        "X-Control-Require-Usage-Tokens-Return": "*",
    }
    if settings["api_key"]:
        # 新版控制台：只要 API Key。
        headers["X-Api-Key"] = settings["api_key"]
    else:
        # 旧版控制台：AppID + Access Token。
        headers["X-Api-App-Id"] = settings["app_id"]
        headers["X-Api-Access-Key"] = settings["access_key"]
    return headers


# 火山返回码 → 用户能自己动手的说法。这些文案会显示在页面上，
# 所以只描述原因与去处，不回显服务端响应体。
# 注意：统一以「豆包配音」开头——server 只放行这个前缀的 ServiceError。
_ERROR_HINTS = {
    "45000010": "豆包配音鉴权失败：API Key 无效，请确认填的是「语音技术控制台」的 Key，而不是方舟 ark- 开头的 Key",
    "45000030": "豆包配音未开通：这个 Key 所属项目还没开通「语音合成大模型」，"
                "请到火山引擎控制台「开通管理」里开通，并确认 Key 与开通的服务在同一个项目",
    "45000001": "豆包配音参数不正确：多半是音色 ID 与资源版本不匹配（2.0 音色配 seed-tts-2.0）",
    "45000002": "豆包配音请求太频繁，请稍后再试",
    "45000151": "豆包配音音色不可用：请确认音色 ID 在控制台音色库里，且已开通该音色",
}
_QUOTA_HINT = "豆包配音额度或并发已用完：请到控制台查看资源包余量与并发上限"

# 流式接口的正常返回码：0 = 音频分片，20000000 = 本次合成正常结束（message=OK）。
# 20000000 那一行只带 usage，不是错误；把它当失败会误报「合成失败：服务返回码 20000000」。
_OK_CODES = frozenset({0, 20000000})


def _is_ok_code(code) -> bool:
    """返回码可能是 int 也可能是字符串；无法解析的一律当失败。"""
    try:
        return int(code) in _OK_CODES
    except (TypeError, ValueError):
        return False


def _failure_text(status: int, detail: str) -> str:
    code = ""
    match = re.search(r'"code"\s*:\s*"?(\d+)"?', detail or "")
    if match:
        code = match.group(1)
    if code in _ERROR_HINTS:
        return _ERROR_HINTS[code]
    low = (detail or "").lower()
    if "quota" in low or "exceeded" in low:
        return _QUOTA_HINT
    if status in (401, 403):
        return "豆包配音鉴权失败：请检查 API Key，或 AppID + Access Token 是否配对"
    if status == 429:
        return "豆包配音调用太频繁或额度用完，请稍后再试"
    if code:
        return f"豆包配音请求失败：HTTP {status}（服务返回码 {code}）"
    return f"豆包配音请求失败：HTTP {status}，请检查接口地址与资源版本"


def _iter_json_objects(text: str):
    """响应体可能一行多个 JSON，也可能被 chunk 切断；用 raw_decode 扫。"""
    decoder = json.JSONDecoder()
    index, total = 0, len(text)
    while index < total:
        while index < total and text[index] in " \r\n\t":
            index += 1
        if index >= total:
            return
        try:
            obj, end = decoder.raw_decode(text, index)
        except ValueError:
            newline = text.find("\n", index)
            if newline < 0:
                return
            index = newline + 1
            continue
        index = end
        if isinstance(obj, dict):
            yield obj


def synthesize_line(settings: dict, text: str) -> tuple[bytes, dict]:
    """一次请求合成一句话，返回 (mp3 字节, 收据字段)。"""
    import urllib.error
    import urllib.request

    request_id = uuid.uuid4().hex
    payload = {
        "user": {"uid": "avv-workbench"},
        "req_params": {
            "text": text,
            "speaker": settings["voice"],
            "audio_params": {"format": "mp3", "sample_rate": 24000, "speech_rate": 0},
        },
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf8")
    req = urllib.request.Request(
        settings["endpoint"], data=body, headers=_headers(settings, request_id), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        # 不把服务端响应体透给页面：只给可操作的固定文案，细节留在 stage 日志。
        detail = ""
        try:
            detail = exc.read()[:2000].decode("utf-8", "replace")
        except Exception:
            detail = ""
        raise RuntimeError(_failure_text(exc.code, detail)) from None
    except Exception:
        raise RuntimeError("连不上豆包配音服务，请确认这台电脑能访问 openspeech.bytedance.com") from None

    chunks: list[bytes] = []
    objects = 0
    usage_chars = 0
    for obj in _iter_json_objects(raw.decode("utf-8", "replace")):
        objects += 1
        code = obj.get("code")
        if code is not None and not _is_ok_code(code):
            hint = _ERROR_HINTS.get(str(code))
            raise RuntimeError(hint or f"豆包配音合成失败：服务返回码 {code}")
        data = obj.get("data")
        if isinstance(data, str) and data:
            try:
                chunks.append(base64.b64decode(data))
            except Exception:
                raise RuntimeError("豆包配音返回的音频片段无法解码，请重试") from None
        usage = obj.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("text_words"), int):
            usage_chars = max(usage_chars, int(usage["text_words"]))
    audio = b"".join(chunks)
    if not audio:
        raise RuntimeError("豆包配音没有返回音频：请确认音色 ID 与资源版本匹配（2.0 音色需 seed-tts-2.0）")
    receipt = {
        "engine": "doubao",
        "code": 0,
        "objects": int(objects),
        "chunks": len(chunks),
        "audio_bytes": len(audio),
        "chars": int(usage_chars or len(text)),
        "speaker": settings["voice"],
        "resource_id": settings["resource_id"],
        "request_id": request_id,
    }
    return audio, receipt


def _write_pcm16(ffmpeg: str, audio: bytes, dest: Path) -> int:
    """mp3 片段 -> 24kHz 单声道 PCM16 WAV。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = dest.with_name(dest.name + ".raw.tmp.mp3")
    tmp = dest.with_name(dest.name + ".wav.tmp.wav")
    raw.write_bytes(audio)
    try:
        cmd = [str(ffmpeg), "-nostdin", "-n", "-v", "error", "-f", "mp3", "-i", str(raw),
               "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp)]
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if run.returncode or not tmp.is_file():
            raise RuntimeError("豆包配音音频转码失败，请重试")
        os.replace(tmp, dest)
    finally:
        for p in (raw, tmp):
            try:
                p.unlink()
            except OSError:
                pass
    return _check_pcm16(dest)


def _check_pcm16(path: Path) -> int:
    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 24000):
            raise RuntimeError("豆包配音输出必须是 24kHz 单声道 PCM16")
        frames = f.getnframes()
        if frames <= 0:
            raise RuntimeError("豆包配音输出为空")
    return int(frames)


def synthesize(request: dict, out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    voice = validate_doubao_voice(request.get("voice") or request.get("doubao_voice"))
    lines = request.get("lines") or [request.get("text", "")]
    if not isinstance(lines, list) or not lines:
        raise VoiceEngineError("豆包配音文字为空")
    if any(not isinstance(x, str) or not x.strip() for x in lines):
        raise VoiceEngineError("豆包配音文字为空")
    if any(len(x) > MAX_LINE_CHARS for x in lines):
        raise VoiceEngineError(f"单句不能超过 {MAX_LINE_CHARS} 字，请先断句")
    speed = float(request.get("speed", 1.0))
    if not 0.85 <= speed <= 1.5:
        raise VoiceEngineError("语速需在 0.85–1.5 之间")

    settings = _resolve_settings(request, _load_secret(out, request))
    settings["voice"] = voice
    ffmpeg = str(request.get("ffmpeg") or "ffmpeg")

    result = {
        "success": False, "engine": "doubao", "completion": "cloud_complete",
        "voice": voice, "resource_id": settings["resource_id"], "speed": speed, "voices": [],
    }
    for index, line in enumerate(lines):
        audio, line_receipt = synthesize_line(settings, line)
        dest = out / f"voice_{index:03d}.wav"
        if dest.exists():
            raise RuntimeError(f"voice output already exists: {dest.name}")
        _write_pcm16(ffmpeg, audio, dest)
        if abs(speed - 1.0) > 1e-9:
            apply_speed_wav(ffmpeg, dest, speed)
        receipt = {"voices": [{"file": dest.name, "samples": 0, "sha256": ""}]}
        _normalize_loudness(ffmpeg, out, receipt)
        if receipt.get("loudness_warning"):
            raise RuntimeError("豆包配音音量归一化失败，请重试")
        trim_wav_edges(dest)
        # Cloud TTS ends lines with a decaying exhale; kept intact it makes the
        # AAC tail-correlation gate fail for the whole render.  See pacing.
        trim_wav_breath(dest)
        samples = _check_pcm16(dest)
        result["voices"].append({
            "index": index,
            "file": dest.name,
            "samples": samples,
            "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
            "eos": dict(line_receipt, engine="doubao", complete=True),
            "completion": "cloud_complete",
        })
    result["success"] = True
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    result = {"success": False, "engine": "doubao", "voices": []}
    try:
        req = json.loads(Path(argv[0]).read_text(encoding="utf8"))
        result = synthesize(req, argv[1])
    except Exception as exc:
        result.update(error=str(exc), traceback=traceback.format_exc())
    Path(argv[1]).mkdir(parents=True, exist_ok=True)
    (Path(argv[1]) / "voice-result.json").write_text(
        json.dumps(result, ensure_ascii=False), encoding="utf8"
    )
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
