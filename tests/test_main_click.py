# -*- coding: utf-8 -*-
"""TikTok 点击版界面逻辑测试：假 app / 假引擎，不连网络。

真登录/真下载需要用户自己的 Cookie、device_id 和代理，
由用户实测。
"""

import asyncio
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import main_click
from src.application.main_click import (
    ClickCore,
    classify_link,
    extract_account_url,
    parse_links_text,
)
from src.link.extractor import ExtractorTikTok


class FakeLinks:
    last_proxy = None
    last_message = ""

    async def run(self, url, type_="user", proxy=None):
        FakeLinks.last_proxy = proxy
        if type_ != "user":
            return []
        match = re.search(r"tiktok\.com/@([A-Za-z0-9_.-]+)", url)
        if match:
            return [f"sec-{match.group(1)}"]
        return ["sec-short"] if "vt.tiktok.com" in url else []

    async def test_proxy(self, proxy=None):
        FakeLinks.last_proxy = proxy
        if proxy:
            return True, "代理通了：程序能通过代理连上 TikTok。"
        return False, "连不上 TikTok：现在没填代理，是直连。填好代理地址再试。"


class FakeEngine:
    instances = []
    nickname = "测试主播"
    unique_id = "testuser"

    def __init__(self, parameter, database, server_mode=False):
        assert server_mode is True
        self.parameter = parameter
        self.links_tiktok = FakeLinks()
        self.accounts_tiktok = []
        self.calls = []
        FakeEngine.instances.append(self)

    async def account_detail_handle(self, links):
        self.calls.append(("account_handle", links))

    async def account_detail_batch_tiktok(self):
        self.calls.append(("account_saved_all",))

    async def get_user_info_data(
        self, tiktok=True, cookie=None, proxy=None, unique_id="", sec_user_id="", quiet=False
    ):
        assert tiktok is True
        if not self.nickname:
            return {}
        return {
            "user": {
                "nickname": self.nickname,
                "uniqueId": sec_user_id[4:] if sec_user_id.startswith("sec-") else self.unique_id,
                "secUid": sec_user_id,
            }
        }

    async def check_sec_user_id(self, url, tiktok=True):
        assert tiktok is True
        match = re.search(r"@([A-Za-z0-9_.-]+)", url)
        return f"sec-{match.group(1)}" if match else ""

    async def deal_account_detail(self, index, sec_user_id, **kwargs):
        self.calls.append(("deal_one", index, sec_user_id, kwargs))
        return True


class FakeSettings:
    def __init__(self):
        self.console = None
        self.data = {
            "album_threshold": 2,
            "accounts_urls_tiktok": [
                {
                    "mark": "",
                    "url": "",
                    "tab": "",
                    "earliest": "",
                    "latest": "",
                    "enable": True,
                }
            ],
            "cookie_tiktok": "",
            "proxy_tiktok": "",
            "browser_info_tiktok": {"device_id": ""},
        }

    def read(self):
        import copy

        return copy.deepcopy(self.data)

    def update(self, data):
        import copy

        self.data = copy.deepcopy(data)


class FakeCookie:
    def __init__(self, settings):
        self.console = None
        self.settings = settings
        self.saved = None

    def run(self, cookie, tiktok=True):
        assert tiktok is True
        if "sessionid" not in cookie:
            return False
        self.saved = cookie
        data = self.settings.read()
        data["cookie_tiktok"] = {"sessionid_ss": "saved-secret"}
        self.settings.update(data)
        return True


class FakeRecorder:
    def __init__(self):
        self.deleted = []

    async def list_authors(self):
        return [
            ("uid2", "乙作者", "合集作品", 3),
            ("uid1", "甲作者", "账号作品", 5, ("uid1", "uid1b")),
            ("uid3", "丙作者", "", 1),
        ]

    async def delete_by_author(self, uid, source):
        self.deleted.append((uid, source))
        return 5

    async def delete_ids(self, ids):
        self.deleted.append(("ALL", ids))


class FakeDatabase:
    def __init__(self):
        self.updated = []

    async def update_config_data(self, name, value):
        self.updated.append((name, value))


class FakeApp:
    def __init__(self, disclaimer=1):
        self.console = None
        self.settings = FakeSettings()
        self.cookie = FakeCookie(self.settings)
        self.config = {"Record": 1, "Logger": 0}
        if disclaimer is not None:
            self.config["Disclaimer"] = disclaimer
        self.database = FakeDatabase()
        self.recorder = FakeRecorder()
        self.parameter = SimpleNamespace(
            cookie_tiktok_state=True,
            cookie_dict_tiktok={"sessionid_ss": "saved-secret", "foo": "bar"},
            cookie_str_tiktok="",
            root=Path("/tmp"),
            folder_name="Download",
            accounts_urls_tiktok=[],
            album_threshold=2,
            live_folder_music=True,
            video_root_mode=True,
            folder_show_date=True,
            folder_show_type=True,
            folder_show_title=False,
            folder_show_id=False,
            file_show_date=True,
            file_show_type=True,
            file_show_author=True,
            file_show_title=True,
            file_show_id=False,
        )
        self.checked_settings = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def check_config(self):
        pass

    async def check_settings(self, restart=True):
        self.checked_settings += 1
        self.parameter.accounts_urls_tiktok = [
            SimpleNamespace(**item)
            for item in self.settings.data.get("accounts_urls_tiktok") or []
            if item.get("url") and item.get("enable", True)
        ]

    async def change_config(self, key):
        self.config[key] = 0 if self.config[key] else 1
        await self.check_settings()


def make_core(monkeypatch, disclaimer=1):
    monkeypatch.setattr(main_click, "TikTok", FakeEngine)
    monkeypatch.setattr(main_click, "system_proxy", lambda: "")
    FakeEngine.instances.clear()
    FakeEngine.nickname = "测试主播"
    FakeEngine.unique_id = "testuser"
    app = FakeApp(disclaimer=disclaimer)
    core = ClickCore(app_factory=lambda: app)
    core.start()
    return core, app


def wait_event(core, kind, timeout=5):
    deadline = time.time() + timeout
    seen = []
    while time.time() < deadline:
        try:
            event_kind, payload = core.events.get(timeout=0.2)
        except Exception:
            continue
        seen.append((event_kind, payload))
        if event_kind == kind:
            return payload, seen
    raise AssertionError(f"等不到事件 {kind}，已收到：{seen}")


def wait_job_done(core, timeout=5):
    deadline = time.time() + timeout
    logs = []
    while time.time() < deadline:
        kind, payload = core.events.get(timeout=0.2)
        if kind == "log":
            logs.append(payload)
        if kind == "job" and payload[0] is False:
            return logs
    raise AssertionError("任务没有结束")


def submit_and_wait(core, title, factory):
    ok, error = core.submit(title, factory)
    assert ok, error
    return wait_job_done(core)


def all_calls():
    return [c for e in FakeEngine.instances for c in e.calls]


def test_only_account_download_no_live_mix_txt():
    for name in (
        "job_live_link",
        "job_mix_link",
        "job_mix_saved",
        "job_account_txt",
        "job_recover_cookie",
    ):
        assert not hasattr(ClickCore, name)


def test_classify_link_all_formats():
    account = ("account", "https://www.tiktok.com/@ari_n3ko")
    # 用户给的两个真链接：带分享参数的和干净的
    assert classify_link(
        "https://www.tiktok.com/@ari_n3ko?_r=1&_t=ZP-9CGloIhulRe"
    ) == account
    assert classify_link("https://www.tiktok.com/@ari_n3ko") == account
    # 其他用户实际会粘的写法
    assert classify_link(
        "https://www.tiktok.com/@ari_n3ko?lang=zh-Hans"
    ) == account
    assert classify_link("tiktok.com/@ari_n3ko") == account
    assert classify_link("www.tiktok.com/@ari_n3ko/") == account
    assert classify_link("https://m.tiktok.com/@ari_n3ko") == account
    assert classify_link("http://www.tiktok.com/@ari_n3ko/") == account
    assert classify_link(
        "看看这个主播 https://www.tiktok.com/@ari_n3ko?_t=abc 好看"
    ) == account
    assert classify_link("https://www.tiktok.com/@abc.def_123") == (
        "account",
        "https://www.tiktok.com/@abc.def_123",
    )
    # 手机分享短链
    assert classify_link("https://vm.tiktok.com/ZSabc123/") == (
        "short",
        "https://vm.tiktok.com/ZSabc123/",
    )
    assert classify_link("vt.tiktok.com/ZSabc123") == (
        "short",
        "https://vt.tiktok.com/ZSabc123/",
    )
    # 作品链接要分清，不能当主页
    assert classify_link(
        "https://www.tiktok.com/@ari_n3ko/video/1234567890"
    ) == ("video", "")
    assert classify_link("https://www.tiktok.com/@ari_n3ko/photo/123") == (
        "video",
        "",
    )
    assert extract_account_url(
        "https://www.tiktok.com/@ari_n3ko/video/1234567890"
    ) == ""
    assert classify_link("") == ("empty", "")
    assert classify_link("https://example.com/@ari_n3ko") == ("unknown", "")


def test_extractor_sec_uid_patterns():
    assert (
        ExtractorTikTok.extract_sec_uid(
            '{"verified":false,"secUid":"MS4wLjABAAAAabc"}'
        )
        == "MS4wLjABAAAAabc"
    )
    assert (
        ExtractorTikTok.extract_sec_uid('{"secUid":"MS4wLjABAAAAxyz"}')
        == "MS4wLjABAAAAxyz"
    )
    assert ExtractorTikTok.extract_sec_uid("没有") == ""


def test_real_homepage_links_enter_download(monkeypatch):
    # 用户两个真链接都要认出 ari_n3ko 并进入下载流程
    core, app = make_core(monkeypatch)
    try:
        wait_event(core, "ready")
        for link in (
            "https://www.tiktok.com/@ari_n3ko?_r=1&_t=ZP-9CGloIhulRe",
            "https://www.tiktok.com/@ari_n3ko",
        ):
            logs = submit_and_wait(
                core,
                "账号",
                lambda link=link: core.job_account_link(link),
            )
            assert not any("没认出" in ln for ln in logs)
        assert ("account_handle", ["sec-ari_n3ko"]) in all_calls()
        rows = core.list_saved_accounts()
        assert [r["url"] for r in rows] == [
            "https://www.tiktok.com/@ari_n3ko"
        ]
        # 作品链接明确提示，不是没认出
        logs = submit_and_wait(
            core,
            "账号",
            lambda: core.job_account_link(
                "https://www.tiktok.com/@ari_n3ko/video/1234567890"
            ),
        )
        assert any("作品链接，不是主页链接" in ln for ln in logs)
    finally:
        core.shutdown()


def test_extract_account_url():
    assert (
        extract_account_url("看这个 https://www.tiktok.com/@abc.def?lang=zh 好")
        == "https://www.tiktok.com/@abc.def"
    )
    assert extract_account_url("https://vt.tiktok.com/ZS123/") == (
        "https://vt.tiktok.com/ZS123/"
    )
    assert extract_account_url("没有链接") == ""
    assert parse_links_text("  https://www.tiktok.com/@a  ") == (
        "https://www.tiktok.com/@a"
    )


def test_paste_download_auto_saves_and_fills_nickname(monkeypatch):
    core, app = make_core(monkeypatch)
    try:
        wait_event(core, "ready")
        submit_and_wait(
            core,
            "账号",
            lambda: core.job_account_link("https://www.tiktok.com/@testuser"),
        )
        assert ("account_handle", ["sec-testuser"]) in all_calls()
        rows = core.list_saved_accounts()
        assert rows == [
            {
                "mark": "测试主播",
                "url": "https://www.tiktok.com/@testuser",
                "enable": True,
            }
        ]
        # 再下一次不重复保存
        submit_and_wait(
            core,
            "账号",
            lambda: core.job_account_link(
                "https://www.tiktok.com/@TestUser?lang=en"
            ),
        )
        assert len(core.list_saved_accounts()) == 1
    finally:
        core.shutdown()


def test_manual_save_dedupe_delete_and_download_one_all(monkeypatch):
    core, app = make_core(monkeypatch)
    try:
        wait_event(core, "ready")
        submit_and_wait(
            core,
            "保存",
            lambda: core.job_save_account(
                "https://www.tiktok.com/@alice", "爱丽丝"
            ),
        )
        submit_and_wait(
            core,
            "保存",
            lambda: core.job_save_account("https://www.tiktok.com/@bob"),
        )
        rows = core.list_saved_accounts()
        assert [r["url"] for r in rows] == [
            "https://www.tiktok.com/@alice",
            "https://www.tiktok.com/@bob",
        ]
        assert rows[0]["mark"] == "爱丽丝"
        # 只下一个
        submit_and_wait(
            core,
            "下一个",
            lambda: core.job_account_saved_one("https://www.tiktok.com/@alice"),
        )
        deal = [c for c in all_calls() if c[0] == "deal_one"]
        assert len(deal) == 1 and deal[0][2] == "sec-alice"
        # 下载全部
        submit_and_wait(core, "全部", core.job_account_saved)
        assert ("account_saved_all",) in all_calls()
        # 删除
        submit_and_wait(
            core,
            "删除",
            lambda: core.job_delete_saved_account(
                "https://www.tiktok.com/@alice"
            ),
        )
        assert [r["url"] for r in core.list_saved_accounts()] == [
            "https://www.tiktok.com/@bob"
        ]
        # 非主页链接不保存
        logs = submit_and_wait(
            core,
            "保存",
            lambda: core.job_save_account("https://example.com/@alice"),
        )
        assert any("没有完成" in ln for ln in logs)
    finally:
        core.shutdown()


def test_cookie_device_proxy_and_toggles(monkeypatch):
    core, app = make_core(monkeypatch)
    try:
        status, _ = wait_event(core, "ready")
        assert status["cookie_saved"] is True
        assert "sessionid_ss=saved-secret" in status["cookie_text"]
        assert status["device_id"] == "" and status["proxy"] == ""
        submit_and_wait(
            core,
            "保存 Cookie",
            lambda: core.job_save_cookie("sessionid_ss=abc; other=1"),
        )
        assert app.cookie.saved.startswith("sessionid_ss=")
        submit_and_wait(
            core,
            "保存登录信息",
            lambda: core.job_save_login_extra("123456789", "127.0.0.1:7897"),
        )
        assert app.settings.data["browser_info_tiktok"]["device_id"] == "123456789"
        assert app.settings.data["proxy_tiktok"] == "http://127.0.0.1:7897"
        status = core.status()
        assert status["device_id"] == "123456789"
        assert status["proxy"] == "http://127.0.0.1:7897"
        submit_and_wait(core, "切换记录", lambda: core.job_toggle("Record"))
        assert app.config["Record"] == 0
        values = {key: False for key in main_click.RULE_BOOL_KEYS}
        values["album_threshold"] = 3
        values["live_folder_music"] = True
        submit_and_wait(core, "保存规则", lambda: core.job_save_rules(values))
        assert app.settings.data["album_threshold"] == 3
    finally:
        core.shutdown()


def test_system_proxy_autofill(monkeypatch):
    monkeypatch.setattr(
        main_click, "system_proxy", lambda: "http://127.0.0.1:7897"
    )
    monkeypatch.setattr(main_click, "TikTok", FakeEngine)
    FakeEngine.instances.clear()
    app = FakeApp()
    core = ClickCore(app_factory=lambda: app)
    core.start()
    try:
        status, _ = wait_event(core, "ready")
        assert app.settings.data["proxy_tiktok"] == "http://127.0.0.1:7897"
        assert status["proxy"] == "http://127.0.0.1:7897"
    finally:
        core.shutdown()


def test_records_merge_search_delete_clear(monkeypatch):
    core, app = make_core(monkeypatch)
    try:
        wait_event(core, "ready")

        async def check():
            rows = await core.list_authors()
            assert [r["name"] for r in rows] == ["甲作者", "乙作者", "丙作者"]
            assert rows[0]["uids"] == ["uid1", "uid1b"]
            assert [r["name"] for r in await core.list_authors("甲")] == ["甲作者"]
            await core.job_delete_author(rows[0]["uids"], "账号作品", "甲作者")
            await core.job_clear_records()

        submit_and_wait(core, "记录", check)
        assert (["uid1", "uid1b"], "账号作品") in app.recorder.deleted
        assert ("ALL", "ALL") in app.recorder.deleted
    finally:
        core.shutdown()


def test_stop_cancels_and_restart(monkeypatch):
    core, _app = make_core(monkeypatch)
    try:
        wait_event(core, "ready")

        async def long_job():
            await asyncio.sleep(60)

        ok, error = core.submit("长任务", long_job)
        assert ok, error
        time.sleep(0.3)
        assert core.running
        core.stop()
        logs = wait_job_done(core)
        assert any("已停止" in ln for ln in logs)
        assert not core.running
        submit_and_wait(
            core,
            "保存",
            lambda: core.job_save_account("https://www.tiktok.com/@alice"),
        )
    finally:
        core.shutdown()


def test_no_disclaimer_and_dark_mode(monkeypatch, tmp_path):
    core, app = make_core(monkeypatch, disclaimer=None)
    try:
        _payload, seen = wait_event(core, "ready")
        assert all(kind != "disclaimer" for kind, _ in seen)
        assert app.config["Disclaimer"] == 1
    finally:
        core.shutdown()
    path = tmp_path / "settings.json"
    assert main_click.load_dark_mode(path) is True
    main_click.save_dark_mode(False, path)
    assert main_click.load_dark_mode(path) is False
    assert main_click.window_size(1920, 1080) == (820, 680)
    assert main_click.BUILD_LABEL == "v1.0.8"


def test_streaming_first_page_downloads_before_fetch_done(monkeypatch):
    """边找边下：第一页到手就开下，不等全部页拉完。"""
    from src.application import main_terminal

    events = []

    class FakeAccount:
        def __init__(self, *args, **kwargs):
            self.response = []
            self.earliest = None
            self.latest = None
            self.cursor = 0

        async def early_stop(self):
            pass

        async def run(self, callback=None):
            self.response.extend([{"id": "1"}])
            await callback()
            events.append("fetch-page2-start")
            await asyncio.sleep(0.2)
            self.response.extend([{"id": "2"}])
            await callback()
            events.append("fetch-done")
            return self.response, self.earliest, self.latest

    monkeypatch.setattr(main_terminal, "AccountTikTok", FakeAccount)
    engine = main_terminal.TikTok.__new__(main_terminal.TikTok)
    engine.parameter = SimpleNamespace(proxy_tiktok=None)
    engine.logger = SimpleNamespace(info=lambda *a, **k: None)
    from src.downloader.download import Downloader

    engine.downloader = SimpleNamespace(
        statistics_count=lambda count, label="", **kwargs: None
    )

    async def fake_batch(chunk, **kwargs):
        events.append(f"download-{chunk[0]['id']}")
        count = Downloader.new_count()
        count.downloaded_video.add(chunk[0]["id"])
        count.author_name = "n"
        return count

    engine._batch_process_detail = fake_batch

    result = asyncio.run(engine.deal_account_detail(1, sec_user_id="sec"))
    assert len(result.downloaded_video) == 2
    assert events.index("download-1") < events.index("fetch-done")
    assert "download-2" in events
