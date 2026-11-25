"""Doubao voice synthesis is billed per character; identical copy must not be re-synthesized."""

import json
import wave
from pathlib import Path

import numpy as np

from workbench.config import RuntimeConfig
from workbench.queue import JobQueue
from workbench.service import WorkbenchService
from workbench.store import Store


def make(tmp_path):
    cfg = RuntimeConfig(data_root=str(tmp_path / 'data'), nas_roots=[str(tmp_path)])
    st = Store(tmp_path / 'records.json')
    q = JobQueue(tmp_path / 'jobs.json')
    return WorkbenchService(cfg, st, q, start=False), cfg


def _request(voice='zh_female_vv_uranus_bigtts', speed=1.0, lines=None):
    return {'lines': lines or ['第一句文案', '第二句文案'], 'voice': voice, 'speed': speed}


def _write_wav(path, n=4800):
    pcm = (np.sin(np.arange(n) * 0.05) * 12000).astype('<i2')
    with wave.open(str(path), 'wb') as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(pcm.tobytes())


def _receipt(lines, workdir):
    voices = []
    for i in range(len(lines)):
        name = f'voice_{i:03d}.wav'
        _write_wav(workdir / name)
        from workbench.media import sha256
        voices.append({'index': i, 'file': name, 'samples': 4800, 'sha256': sha256(workdir / name),
                       'eos': {'engine': 'doubao', 'code': 0, 'chars': 10, 'complete': True}})
    return {'success': True, 'engine': 'doubao', 'speed': 1.0, 'voice': 'zh_female_vv_uranus_bigtts', 'voices': voices}


def test_key_is_stable_and_discriminates(tmp_path):
    svc, _ = make(tmp_path)
    k1 = svc._voice_cache_key('doubao', _request())
    k2 = svc._voice_cache_key('doubao', _request())
    assert k1 == k2
    assert k1 != svc._voice_cache_key('doubao', _request(voice='zh_female_cancan_uranus_bigtts'))
    assert k1 != svc._voice_cache_key('doubao', _request(speed=1.15))
    assert k1 != svc._voice_cache_key('doubao', _request(lines=['不同文案']))


def test_put_then_get_roundtrip(tmp_path):
    svc, cfg = make(tmp_path)
    workdir = tmp_path / 'job-a'
    workdir.mkdir()
    req = _request()
    receipt = _receipt(req['lines'], workdir)
    key = svc._voice_cache_key('doubao', req)
    svc._voice_cache_put(key, workdir, receipt)
    dest = tmp_path / 'job-b'
    dest.mkdir()
    got = svc._voice_cache_get(key, len(req['lines']), dest)
    assert got is not None and got.get('success') is True
    for v in got['voices']:
        assert (dest / v['file']).is_file()


def test_tampered_cache_is_rejected(tmp_path):
    svc, cfg = make(tmp_path)
    workdir = tmp_path / 'job-a'
    workdir.mkdir()
    req = _request()
    receipt = _receipt(req['lines'], workdir)
    key = svc._voice_cache_key('doubao', req)
    svc._voice_cache_put(key, workdir, receipt)
    # Flip a byte inside the cached wav: the sha gate must refuse it.
    cached_wav = Path(cfg.data_root) / 'voice-cache' / key / receipt['voices'][0]['file']
    raw = bytearray(cached_wav.read_bytes())
    raw[-3] ^= 0xFF
    cached_wav.write_bytes(bytes(raw))
    dest = tmp_path / 'job-b'
    dest.mkdir()
    assert svc._voice_cache_get(key, len(req['lines']), dest) is None


def test_incomplete_cache_is_rejected(tmp_path):
    svc, _ = make(tmp_path)
    workdir = tmp_path / 'job-a'
    workdir.mkdir()
    req = _request()
    receipt = _receipt(req['lines'], workdir)
    key = svc._voice_cache_key('doubao', req)
    svc._voice_cache_put(key, workdir, receipt)
    # Delete one cached wav: entry must be refused, not half-copied.
    (cfg_root := tmp_path / 'data' / 'voice-cache' / key / receipt['voices'][-1]['file']).unlink()
    dest = tmp_path / 'job-b'
    dest.mkdir()
    assert svc._voice_cache_get(key, len(req['lines']), dest) is None


def test_existing_entry_is_never_overwritten(tmp_path):
    svc, cfg = make(tmp_path)
    workdir = tmp_path / 'job-a'
    workdir.mkdir()
    req = _request()
    receipt = _receipt(req['lines'], workdir)
    key = svc._voice_cache_key('doubao', req)
    svc._voice_cache_put(key, workdir, receipt)
    original = json.loads((Path(cfg.data_root) / 'voice-cache' / key / 'voice-result.json').read_text())
    # A different receipt for the same key must not clobber the first cache.
    other = dict(receipt)
    other['voices'] = []
    svc._voice_cache_put(key, workdir, other)
    now = json.loads((Path(cfg.data_root) / 'voice-cache' / key / 'voice-result.json').read_text())
    assert now == original
