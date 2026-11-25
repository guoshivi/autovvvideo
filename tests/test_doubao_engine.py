"""豆包（火山引擎）云端配音：配置边界、请求构造与端到端落地。

这里不访问真实服务：HTTP 部分用一个本地 mock 服务返回和官方一致的
「每行一个 JSON、data 为 base64 音频片段」结构，验证的是适配器本身。
"""
import base64
import json
import subprocess
import threading
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from workbench.config import RuntimeConfig
from workbench.settings import ProductionSettings
from workbench.voice_engines import (DOUBAO_PRESETS, VoiceEngineError,
                                     require_doubao_config, validate_doubao_voice,
                                     validate_engine, validate_preview_payload)

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ROOT / 'tools' / 'ffmpeg'


def test_engine_allowlist_accepts_vox_and_doubao_only():
    assert validate_engine('vox') == 'vox'
    assert validate_engine('doubao') == 'doubao'
    for bad in ('qwen', 'other', '', None, 1):
        with pytest.raises(VoiceEngineError):
            validate_engine(bad)


def test_doubao_voice_accepts_builtin_and_custom_ids():
    for voice in DOUBAO_PRESETS:
        assert validate_doubao_voice(voice) == voice
    # 控制台里新出的音色也要能直接用，不必等我们更新预设表。
    assert validate_doubao_voice(' zh_female_new_uranus_bigtts ') == 'zh_female_new_uranus_bigtts'
    for bad in ('bad voice', 'a/b', '', '带中文', None, 'x'):
        with pytest.raises(VoiceEngineError):
            validate_doubao_voice(bad)


def test_doubao_config_requires_a_credential_pair():
    cfg = RuntimeConfig()
    with pytest.raises(VoiceEngineError, match='还没配密钥'):
        require_doubao_config(cfg, {})
    # appid 单独存在不算配置完整
    with pytest.raises(VoiceEngineError, match='还没配密钥'):
        require_doubao_config(cfg, {'doubao_tts_app_id': 'app'})
    ok = require_doubao_config(cfg, {'doubao_tts_api_key': 'k-1'})
    assert ok['resource_id'] == 'seed-tts-2.0'
    assert ok['voice'] in DOUBAO_PRESETS
    legacy = require_doubao_config(cfg, {'doubao_tts_app_id': 'app', 'doubao_tts_access_key': 'tok'})
    assert legacy['app_id'] == 'app'


def test_doubao_config_rejects_plain_http_and_unknown_resource():
    cfg = RuntimeConfig()
    with pytest.raises(VoiceEngineError, match='HTTPS'):
        require_doubao_config(cfg, {'doubao_tts_api_key': 'k', 'doubao_tts_endpoint': 'http://openspeech.bytedance.com/api/v3/tts/unidirectional'})
    with pytest.raises(VoiceEngineError, match='资源版本'):
        require_doubao_config(cfg, {'doubao_tts_api_key': 'k', 'doubao_tts_resource_id': 'seed-tts-9.9'})


def test_doubao_settings_override_wins_and_blank_means_cleared():
    from workbench.voice_engines import doubao_settings

    cfg = RuntimeConfig(doubao_tts_api_key='from-config', doubao_tts_voice='zh_male_m191_uranus_bigtts')
    merged = doubao_settings(cfg, {'doubao_tts_voice': 'zh_female_cancan_uranus_bigtts'})
    assert merged['voice'] == 'zh_female_cancan_uranus_bigtts'
    assert merged['api_key'] == 'from-config'
    cleared = doubao_settings(cfg, {'doubao_tts_api_key': ''})
    assert cleared['api_key'] == ''


def test_settings_accept_doubao_engine_and_voice():
    snap = ProductionSettings.from_dict({'voice_engine': 'doubao', 'doubao_voice': 'zh_male_taocheng_uranus_bigtts'}).snapshot()
    assert snap['voice_engine'] == 'doubao' and snap['doubao_voice'] == 'zh_male_taocheng_uranus_bigtts'
    with pytest.raises(ValueError):
        ProductionSettings.from_dict({'voice_engine': 'doubao', 'doubao_voice': 'bad id!'})


def test_preview_payload_uses_doubao_default_voice():
    payload = validate_preview_payload({'engine': 'doubao', 'text': '你好'})
    assert payload['voice'] == 'zh_female_vv_uranus_bigtts'
    assert payload['speed'] == 1.0


def test_json_stream_parser_handles_split_and_concatenated_lines():
    from workbench.doubao_tts_worker import _iter_json_objects

    text = '{"code":0,"data":"AA=="}\n{"code":0,"data":"BB=="}{"code":0,"data":"CC=="}\n{"code":'
    rows = list(_iter_json_objects(text))
    assert [r.get('data') for r in rows] == ['AA==', 'BB==', 'CC==']


def test_headers_switch_between_new_and_legacy_credentials():
    from workbench.doubao_tts_worker import _headers

    base = {'resource_id': 'seed-tts-2.0', 'api_key': 'k-1', 'app_id': '', 'access_key': ''}
    new = _headers(base, 'req-1')
    assert new['X-Api-Key'] == 'k-1' and 'X-Api-App-Id' not in new
    assert new['X-Api-Resource-Id'] == 'seed-tts-2.0' and new['X-Api-Request-Id'] == 'req-1'
    old = _headers(dict(base, api_key='', app_id='app-1', access_key='tok-1'), 'req-2')
    assert old['X-Api-App-Id'] == 'app-1' and old['X-Api-Access-Key'] == 'tok-1' and 'X-Api-Key' not in old


@pytest.mark.skipif(not FFMPEG.is_file(), reason='需要项目内 tools/ffmpeg')
def test_synthesize_end_to_end_with_mock_service(tmp_path):
    from workbench.doubao_tts_worker import synthesize

    sample = Path(tmp_path) / 'sample.mp3'
    subprocess.run([str(FFMPEG), '-nostdin', '-y', '-v', 'error', '-f', 'lavfi',
                    '-i', 'sine=frequency=440:duration=1.2', '-c:a', 'libmp3lame',
                    '-ar', '24000', '-ac', '1', str(sample)], check=True)
    payload = sample.read_bytes()
    half = len(payload) // 2
    chunks = [base64.b64encode(payload[:half]).decode(), base64.b64encode(payload[half:]).decode()]
    seen = {'headers': None, 'bodies': []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get('Content-Length') or 0)
            seen['headers'] = dict(self.headers)
            seen['bodies'].append(json.loads(self.rfile.read(length) or b'{}'))
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            # 真实服务最后一帧是 code=20000000 / message=OK 的结束标记，
            # 只带 usage 不带音频；它必须被当成正常结束而不是错误。
            for obj in ({'code': 0, 'message': 'OK'},
                        {'code': 0, 'data': chunks[0]},
                        {'code': 0, 'data': chunks[1], 'sentence': {'text': '第二句'}},
                        {'code': 20000000, 'message': 'OK', 'data': '',
                         'usage': {'text_words': 4}}):
                self.wfile.write((json.dumps(obj) + '\n').encode())
            self.wfile.flush()

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        out = Path(tmp_path) / 'job'
        secret = Path(tmp_path) / '.doubao-secret.json'
        secret.write_text(json.dumps({'api_key': 'test-key'}), encoding='utf8')
        result = synthesize({
            'lines': ['第一句', '第二句'],
            'voice': 'zh_female_vv_uranus_bigtts',
            'speed': 1.0,
            'ffmpeg': str(FFMPEG),
            'endpoint': f'http://127.0.0.1:{server.server_port}/api/v3/tts/unidirectional',
            'doubao_secret_file': str(secret),
        }, out)
    finally:
        server.shutdown()

    assert result['success'] is True and result['engine'] == 'doubao'
    assert len(result['voices']) == 2
    for row in result['voices']:
        with wave.open(str(out / row['file']), 'rb') as f:
            assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, 24000)
            assert f.getnframes() > 0
        eos = row['eos']
        assert eos['engine'] == 'doubao' and eos['code'] == 0 and eos['complete'] is True
        assert eos['chunks'] == 2 and eos['audio_bytes'] == len(payload)
        assert eos['resource_id'] == 'seed-tts-2.0' and eos['speaker'] == 'zh_female_vv_uranus_bigtts'
    # 密钥只在请求头里出现，且工作目录里读完即删
    assert seen['headers']['X-Api-Key'] == 'test-key'
    assert not secret.exists()
    assert 'test-key' not in (out / 'voice_000.wav').name
    body = seen['bodies'][0]['req_params']
    assert body['speaker'] == 'zh_female_vv_uranus_bigtts'
    assert body['audio_params'] == {'format': 'mp3', 'sample_rate': 24000, 'speech_rate': 0}


@pytest.mark.skipif(not FFMPEG.is_file(), reason='需要项目内 tools/ffmpeg')
def test_synthesize_surfaces_server_error_code(tmp_path):
    from workbench.doubao_tts_worker import synthesize

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get('Content-Length') or 0)
            self.rfile.read(length)
            self.send_response(200)
            self.end_headers()
            self.wfile.write((json.dumps({'code': 45000010, 'message': 'invalid speaker'}) + '\n').encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        secret = Path(tmp_path) / '.doubao-secret.json'
        secret.write_text(json.dumps({'api_key': 'k'}), encoding='utf8')
        with pytest.raises(RuntimeError, match='豆包配音鉴权失败'):
            synthesize({'lines': ['你好'], 'voice': 'zh_female_vv_uranus_bigtts', 'ffmpeg': str(FFMPEG),
                        'endpoint': f'http://127.0.0.1:{server.server_port}/api/v3/tts/unidirectional',
                        'doubao_secret_file': str(secret)}, Path(tmp_path) / 'job')
    finally:
        server.shutdown()


def test_failure_text_maps_volcengine_codes():
    """45000030 是「服务未开通」，必须给出开通路径而不是裸错误码。"""
    from workbench.doubao_tts_worker import _failure_text
    not_open = _failure_text(403, '{"header":{"code":45000030,"message":"[resource_id=volc.seedtts.default] requested resource not granted"}}')
    assert '未开通' in not_open and '开通管理' in not_open
    assert not_open.startswith('豆包配音')          # server 只放行这个前缀
    bad_key = _failure_text(401, '{"header":{"code":45000010,"message":"Invalid X-Api-Key"}}')
    assert '鉴权失败' in bad_key and 'ark-' in bad_key
    # 没有可识别返回码时也要说人话，且不泄漏响应体
    plain = _failure_text(500, 'internal boom')
    assert 'HTTP 500' in plain and 'boom' not in plain


def test_stream_end_marker_is_not_a_failure():
    """火山流式接口用 code=20000000 表示「本次合成正常结束」。

    线上实测（seed-tts-2.0）最后一帧就是 {"code":20000000,"message":"OK",...}，
    只带 usage 不带音频；早期实现把它当错误码，导致音频已经收全却报
    「合成失败：服务返回码 20000000」。
    """
    from workbench.doubao_tts_worker import _is_ok_code
    assert _is_ok_code(0) is True
    assert _is_ok_code(20000000) is True
    assert _is_ok_code('20000000') is True          # 服务端可能把码写成字符串
    for bad in (45000010, 45000030, 'unknown', None, {}):
        assert _is_ok_code(bad) is False

