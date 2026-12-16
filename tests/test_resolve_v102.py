# -*- coding: utf-8 -*-
"""v1.0.2 解析修复测试：代理不被清空、兜底解析、失败分类。"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import main_click
from src.config.parameter import Parameter
from src.link import extractor as extractor_module
from src.link.extractor import ExtractorTikTok
from src.link.requester import Requester, ResolveDiagnostic, mask_proxy
from tests.test_main_click import FakeLinks, make_core, submit_and_wait, wait_event


def test_proxy_is_never_cleared_by_a_failed_test():
    parameter = Parameter.__new__(Parameter)
    parameter.console = SimpleNamespace(warning=lambda *a, **k: None)
    check = parameter._Parameter__check_proxy
    # 以前这里会真请求 explore，失败就返回 None 变直连；
    # 现在只整理地址，用户填了什么就一直用什么
    assert check("http://127.0.0.1:7897") == "http://127.0.0.1:7897"
    assert check({"https://": "http://127.0.0.1:7897"}) == (
        "http://127.0.0.1:7897"
    )
    assert check("") is None
    assert check(None) is None


def test_structured_data_matches_username():
    data = {
        "__DEFAULT_SCOPE__": {
            "webapp.user-detail": {
                "userInfo": {
                    "user": {
                        "uniqueId": "ari_n3ko",
                        "secUid": "MS4wLjABAAAA-target",
                    }
                }
            },
            "recommend": {
                "uniqueId": "someone_else",
                "secUid": "MS4wLjABAAAA-other",
            },
        }
    }
    html = (
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" '
        'type="application/json">'
        + json.dumps(data)
        + "</script>"
    )
    assert (
        ExtractorTikTok.extract_sec_uid(html, "ari_n3ko")
        == "MS4wLjABAAAA-target"
    )
    sigi = (
        '<script id="SIGI_STATE">'
        + json.dumps(
            {"UserModule": {"users": {"ari_n3ko": {
                "uniqueId": "ari_n3ko",
                "secUid": "MS4wLjABAAAA-sigi",
            }}}}
        )
        + "</script>"
    )
    assert (
        ExtractorTikTok.extract_sec_uid(sigi, "ari_n3ko")
        == "MS4wLjABAAAA-sigi"
    )


def make_extractor(tmp_path, proxy="http://127.0.0.1:7897"):
    params = SimpleNamespace(
        logger=SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            error=lambda *a, **k: None,
        ),
        max_retry=2,
        timeout=5,
        proxy_tiktok=proxy,
        client_tiktok=object(),
        headers_tiktok={"Cookie": "sessionid_ss=secret-value"},
        cookie_dict_tiktok={},
        cookie_str_tiktok="",
        user_agent_tiktok="Mozilla/5.0 TestBrowser",
        diagnostic_path=tmp_path / "解析诊断.txt",
    )
    return ExtractorTikTok(params)


def test_api_fallback_and_diagnostic_has_no_cookie(tmp_path, monkeypatch):
    extractor = make_extractor(
        tmp_path, proxy="http://user:pass@127.0.0.1:7897"
    )
    seen = {}

    async def fake_request(url, content="url", proxy=None, headers=None, stage=""):
        seen["url"] = url
        seen["proxy"] = proxy
        seen["headers"] = headers
        diagnostic = ResolveDiagnostic(
            url=url,
            proxy=proxy,
            status_code=200,
            final_url=url,
            page_length=123,
            kind="ok",
            stage=stage,
        )
        extractor.requester.record_diagnostic(diagnostic)
        return "<html>没有账号信息</html>", diagnostic

    class FakeInfo:
        def __init__(self, params, cookie, proxy, unique_id="", sec_user_id="", quiet=False):
            seen["api_cookie"] = cookie
            seen["api_proxy"] = proxy
            seen["api_user"] = unique_id

        async def run(self):
            return {
                "user": {
                    "uniqueId": "ari_n3ko",
                    "secUid": "MS4wLjABAAAA-api",
                }
            }

    monkeypatch.setattr(
        extractor.requester, "request_with_diagnostic", fake_request
    )
    monkeypatch.setattr(
        "src.interface.info_tiktok.InfoTikTok", FakeInfo
    )
    result = asyncio.run(
        extractor.run("https://www.tiktok.com/@ari_n3ko", "user")
    )
    assert result == ["MS4wLjABAAAA-api"]
    assert seen["proxy"] == "http://user:pass@127.0.0.1:7897"
    assert seen["api_proxy"] == seen["proxy"]
    assert seen["api_user"] == "ari_n3ko"
    assert seen["headers"]["User-Agent"] == "Mozilla/5.0 TestBrowser"
    assert seen["headers"]["Cookie"] == "sessionid_ss=secret-value"
    assert "text/html" in seen["headers"]["Accept"]
    diagnostic_text = (tmp_path / "解析诊断.txt").read_text(
        encoding="utf-8"
    )
    assert "secret-value" not in diagnostic_text
    assert "user:pass" not in diagnostic_text
    assert "***:***@127.0.0.1:7897" in diagnostic_text
    assert "找到 secUid：是" in diagnostic_text
    assert "状态码：200" in diagnostic_text
    assert "页面长度：123" in diagnostic_text


def test_failure_classification_messages():
    network = ResolveDiagnostic(
        url="https://www.tiktok.com/@ari_n3ko",
        proxy="http://127.0.0.1:7897",
        kind="network",
    )
    assert "代理没走通" in network.message
    blocked = ResolveDiagnostic(
        url="https://www.tiktok.com/@ari_n3ko",
        proxy="http://127.0.0.1:7897",
        status_code=403,
        kind="blocked",
    )
    assert "被 TikTok 拦下了（状态码 403）" in blocked.message
    no_account = ResolveDiagnostic(
        url="https://www.tiktok.com/@ari_n3ko",
        status_code=200,
        kind="no_account",
    )
    assert "页面拿到了，但里面没有这个账号的信息" in no_account.message
    assert mask_proxy("http://user:pass@127.0.0.1:7897") == (
        "http://***:***@127.0.0.1:7897"
    )


def test_requester_network_failure_keeps_proxy(tmp_path):
    extractor = make_extractor(tmp_path)

    async def fail_get(url, proxy, headers):
        raise TimeoutError("timed out")

    extractor.requester._get = fail_get
    value, diagnostic = asyncio.run(
        extractor.requester.request_with_diagnostic(
            "https://www.tiktok.com/@ari_n3ko",
            content="text",
            attempts=1,
        )
    )
    assert value is None
    assert diagnostic.kind == "network"
    assert diagnostic.proxy == "http://127.0.0.1:7897"
    assert "代理没走通" in diagnostic.message
    assert (tmp_path / "解析诊断.txt").exists()


def test_test_proxy_job_saves_and_reports(monkeypatch):
    core, app = make_core(monkeypatch)
    try:
        wait_event(core, "ready")
        logs = submit_and_wait(
            core,
            "测试代理",
            lambda: core.job_test_proxy("123456", "127.0.0.1:7897"),
        )
        assert app.settings.data["proxy_tiktok"] == (
            "http://127.0.0.1:7897"
        )
        assert FakeLinks.last_proxy == "http://127.0.0.1:7897"
        assert any("代理通了" in line for line in logs)
        assert main_click.BUILD_LABEL == "v1.0.3"
    finally:
        core.shutdown()
