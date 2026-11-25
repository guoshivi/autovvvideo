#!/usr/bin/env python3
"""跨平台体检（macOS / Windows / Linux），替代只在 Windows 能跑的 doctor.ps1。

用法：
    python3 doctor.py                 # 体检当前目录的 workbench.config.json
    python3 doctor.py --config other.json

输出 PASS / WARN / FAIL，退出码 0=全通过，1=有 FAIL。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IS_MAC = sys.platform == 'darwin'
IS_WIN = os.name == 'nt'
RESULTS: list[tuple[str, str, str]] = []


def record(state: str, name: str, detail: str = '') -> None:
    RESULTS.append((state, name, detail))


def ok(name, detail=''):
    record('PASS', name, detail)


def warn(name, detail=''):
    record('WARN', name, detail)


def fail(name, detail=''):
    record('FAIL', name, detail)


def run(cmd, timeout=60):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None if isinstance(exc, OSError) else subprocess.CompletedProcess(cmd, -1, '', str(exc))


def check_binary(path, label, version_args=('-version',)):
    p = Path(path) if path else None
    if not p or not p.is_file():
        fail(label, f'找不到可执行文件：{path}')
        return False
    if not os.access(p, os.X_OK):
        fail(label, f'没有执行权限：{path}')
        return False
    r = run([str(p), *version_args])
    first = (r.stdout or r.stderr or '').splitlines()[0] if r else ''
    ok(label, first or str(p))
    return True


def check_ffmpeg(cfg):
    ff = cfg.get('ffmpeg', '')
    if not check_binary(ff, 'FFmpeg'):
        return
    r = run([ff, '-hide_banner', '-filters'])
    has_drawtext = bool(r and 'drawtext' in (r.stdout or ''))
    if has_drawtext:
        ok('FFmpeg drawtext（字幕烧录）')
    else:
        fail('FFmpeg drawtext（字幕烧录）', '当前 ffmpeg 没编译 drawtext，字幕无法烧进画面')
    r = run([ff, '-hide_banner', '-encoders'])
    enc = (r.stdout or '') if r else ''
    if 'libx264' in enc:
        ok('FFmpeg libx264 编码器')
    else:
        fail('FFmpeg libx264 编码器', '缺少 libx264，成片无法编码')
    if IS_MAC:
        if 'h264_videotoolbox' in enc:
            ok('FFmpeg VideoToolbox 硬解（可选加速）')
        else:
            warn('FFmpeg VideoToolbox 硬解（可选加速）', '没有也不影响出片，只是慢一点')


def check_fdkaac(cfg):
    p = cfg.get('fdk_encoder', '')
    if not p or not Path(p).is_file():
        fail('FDK-AAC 编码器', f'找不到：{p}')
        return
    r = run([p, '--help'])
    blob = (r.stdout or '') + (r.stderr or '') if r else ''
    if 'fdkaac' in blob.lower() or 'usage' in blob.lower():
        ok('FDK-AAC 编码器', str(p))
    else:
        warn('FDK-AAC 编码器', '能执行但没打印用法，建议实测一次编码')


def check_models(cfg):
    # Vox 是默认的本地配音引擎，它的模型缺了就是硬故障；豆包是云端可选引擎，
    # 由 check_cloud_voice 单独检查密钥。
    for key, label, minimum_mb in (('model_dir', 'EmbeddingGemma-2 模型', 800),
                                   ('voxcpm_model', 'VoxCPM2 模型', 2000)):
        raw = cfg.get(key) or ''
        if not raw:
            fail(label, f'配置缺少 {key}')
            continue
        d = Path(raw)
        if not d.is_absolute():
            d = ROOT / d
        if not d.is_dir():
            fail(label, f'目录不存在：{d}')
            continue
        size_mb = sum(f.stat().st_size for f in d.rglob('*') if f.is_file()) / 1048576
        if size_mb >= minimum_mb:
            ok(label, f'{size_mb:.0f} MB @ {d}')
        else:
            fail(label, f'只有 {size_mb:.0f} MB，像是没下完 @ {d}')


def check_cloud_voice(cfg):
    """豆包云端配音是可选引擎：没配密钥只提示，不影响 Vox 出片。"""
    from urllib.parse import urlsplit

    data_root = Path(cfg.get('data_root') or './data')
    if not data_root.is_absolute():
        data_root = ROOT / data_root
    ov = {}
    p = data_root / 'doubao-tts.json'
    if p.is_file():
        try:
            loaded = json.loads(p.read_text(encoding='utf-8'))
            ov = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            fail('豆包云端配音', f'配置文件损坏：{p}')
            return

    def pick(key, default=''):
        value = ov.get(key, cfg.get(key, default))
        return str(value or '').strip()

    endpoint = pick('doubao_tts_endpoint', 'https://openspeech.bytedance.com/api/v3/tts/unidirectional')
    resource = pick('doubao_tts_resource_id', 'seed-tts-2.0')
    voice = pick('doubao_tts_voice', 'zh_female_vv_uranus_bigtts')
    api_key = pick('doubao_tts_api_key')
    app_id = pick('doubao_tts_app_id')
    access_key = pick('doubao_tts_access_key')
    try:
        scheme = urlsplit(endpoint).scheme
    except ValueError:
        scheme = ''
    if scheme not in ('http', 'https'):
        fail('豆包云端配音', f'接口地址无效：{endpoint}')
        return
    if api_key:
        ok('豆包云端配音', f'已配置 API Key（{resource} / {voice}）')
    elif app_id and access_key:
        ok('豆包云端配音', f'已配置 AppID + Access Token（{resource} / {voice}）')
    else:
        warn('豆包云端配音', '未配置密钥：在页面「豆包设置」里填 API Key（不配也能用 Vox 本地配音）')


def check_python_env(cfg):
    for key, label, probe in (
        ('embedding_python', 'embedding 环境（索引/渲染）',
         'import torch;print("torch",torch.__version__,"mps",getattr(torch.backends,"mps",None) and torch.backends.mps.is_available())'),
        ('voxcpm_python', 'Vox 环境', 'import importlib.metadata as m;print("voxcpm",m.version("voxcpm"))'),
    ):
        raw = cfg.get(key) or ''
        exe = Path(raw) if raw else None
        if not exe or not exe.is_absolute():
            exe = ROOT / raw if raw else None
        if not exe or not exe.is_file():
            fail(label, f'找不到解释器：{raw or "未配置"}')
            continue
        r = run([str(exe), '-c', probe], timeout=300)
        if r is None or r.returncode != 0:
            tail = (r.stderr or '').strip().splitlines()[-1] if r and r.stderr else '执行失败'
            fail(label, tail[:160])
        else:
            ok(label, (r.stdout or '').strip())


def check_font(cfg):
    p = Path(cfg.get('font_path') or '')
    if not p.is_file():
        fail('字幕字体', f'找不到：{p}')
        return
    ok('字幕字体', str(p))


def check_paths(cfg):
    for key in ('data_root', 'output_root'):
        raw = cfg.get(key) or ''
        d = Path(raw) if os.path.isabs(raw) else ROOT / raw
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / '.doctor-probe'
            probe.write_text('ok', encoding='utf8')
            probe.unlink()
            ok(f'{key} 可写', str(d))
        except OSError as exc:
            fail(f'{key} 可写', f'{d}: {exc}')
    for root in cfg.get('nas_roots') or []:
        d = Path(root) if os.path.isabs(root) else ROOT / root
        if d.is_dir():
            ok('素材根目录', str(d))
        else:
            fail('素材根目录', f'不存在：{d}')


def check_platform():
    if IS_MAC:
        ok('平台', f'macOS（{os.uname().machine}），推理走 MPS / CPU')
        if shutil.which('nvidia-smi'):
            warn('平台', '检测到 nvidia-smi，macOS 上不会用到它')
    elif IS_WIN:
        ok('平台', 'Windows')
    else:
        ok('平台', sys.platform)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default=str(ROOT / 'workbench.config.json'))
    args = ap.parse_args(argv)
    cfg_path = Path(args.config)
    if not cfg_path.is_file():
        print(f'找不到配置：{cfg_path}', file=sys.stderr)
        return 1
    cfg = json.loads(cfg_path.read_text(encoding='utf-8-sig'))

    check_platform()
    check_paths(cfg)
    check_ffmpeg(cfg)
    check_fdkaac(cfg)
    check_font(cfg)
    check_models(cfg)
    check_cloud_voice(cfg)
    check_python_env(cfg)

    width = max(len(n) for _, n, _ in RESULTS)
    for state, name, detail in RESULTS:
        print(f'{state:4} {name.ljust(width)}  {detail}')
    fails = sum(1 for s, _, _ in RESULTS if s == 'FAIL')
    warns = sum(1 for s, _, _ in RESULTS if s == 'WARN')
    print(f'\n合计：PASS {len(RESULTS)-fails-warns} / WARN {warns} / FAIL {fails}')
    return 1 if fails else 0


if __name__ == '__main__':
    raise SystemExit(main())
