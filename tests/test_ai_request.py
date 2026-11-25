"""AI 请求层的行为约束：方舟关思考、超时不许冒充断网。"""
import urllib.request

import pytest

from workbench import aicopy

ARK = 'https://ark.cn-beijing.volces.com/api/v3/chat/completions'
DEEPSEEK = 'https://api.deepseek.com/chat/completions'


def test_thinking_is_disabled_only_for_volcengine():
    """seed 系列默认开思考，断句实测 36.6s→1.3s；但别把这个字段发给别家。

    deepseek 之类不认 thinking，发过去是 400。
    """
    payload = {'model': 'doubao-seed-2-1-lite-260915', 'messages': []}
    fast = aicopy._thinking_off(ARK, payload)
    assert fast['thinking'] == {'type': 'disabled'}
    assert 'thinking' not in payload          # 不能改写调用方的原始请求
    assert aicopy._thinking_off(DEEPSEEK, payload) is None
    # 调用方自己指定了思考策略就尊重它
    assert aicopy._thinking_off(ARK, {'messages': [], 'thinking': {'type': 'auto'}}) is None


def test_timeout_is_reported_as_timeout_not_offline(monkeypatch):
    """超时被说成「连不上网」会让人白折腾路由器；两者必须分开报。"""

    class _Opener:
        def open(self, *args, **kwargs):
            raise TimeoutError('The read operation timed out')

    monkeypatch.setattr(urllib.request, 'build_opener', lambda *a, **k: _Opener())
    with pytest.raises(aicopy.AIError) as exc:
        aicopy._post(ARK, {'messages': []}, 'test-key', timeout=90)
    message = str(exc.value)
    assert '响应超时' in message and '90' in message
    assert '连不上' not in message


def test_network_failure_still_reports_offline(monkeypatch):
    class _Opener:
        def open(self, *args, **kwargs):
            raise OSError('network is unreachable')

    monkeypatch.setattr(urllib.request, 'build_opener', lambda *a, **k: _Opener())
    with pytest.raises(aicopy.AIError, match='连不上 AI 服务'):
        aicopy._post(DEEPSEEK, {'messages': []}, 'test-key')
