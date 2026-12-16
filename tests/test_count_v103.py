# -*- coding: utf-8 -*-
"""v1.0.3 计数修复测试：分页累计、全部总计、简略失败不误报。

用户实测：第一页下载 13 个、最后一页 3 个，旧版一页报一次，
最后只剩「下载了：视频 3 个」，看起来像总共只下了 3 个。
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import main_terminal
from src.downloader.download import Downloader
from src.interface.info_tiktok import InfoTikTok
from src.interface.template import APITikTok
from src.translation import _


class FakeLogger:
    def __init__(self):
        self.lines = []

    def info(self, message, *args, **kwargs):
        self.lines.append(str(message))

    def warning(self, message, *args, **kwargs):
        self.lines.append(str(message))

    def error(self, message, *args, **kwargs):
        self.lines.append(str(message))


def make_engine():
    engine = main_terminal.TikTok.__new__(main_terminal.TikTok)
    engine.parameter = SimpleNamespace(proxy_tiktok=None)
    engine.logger = FakeLogger()
    engine.console = SimpleNamespace(print=lambda *a, **k: None)
    downloader = Downloader.__new__(Downloader)
    downloader.log = engine.logger
    engine.downloader = downloader
    return engine


def count_with(video_ids=(), skipped=(), failed=(), name=""):
    count = Downloader.new_count()
    count.downloaded_video.update(video_ids)
    count.skipped_video.update(skipped)
    count.failed_video.update(failed)
    count.author_name = name
    return count


def test_multi_page_counts_merge_into_one_total(monkeypatch):
    """13 + 3 两页，只报一次总数 16，不报每页数字。"""
    pages = [
        [{"id": str(i)} for i in range(13)],
        [{"id": str(i)} for i in range(13, 16)],
    ]

    class FakeAccount:
        def __init__(self, *args, **kwargs):
            self.response = []
            self.earliest = None
            self.latest = None

        async def early_stop(self):
            pass

        async def run(self, callback=None):
            for page in pages:
                self.response.extend(page)
                await callback()
            return self.response, self.earliest, self.latest

    monkeypatch.setattr(main_terminal, "AccountTikTok", FakeAccount)
    engine = make_engine()
    announces = []

    async def fake_batch(chunk, announce=True, **kwargs):
        announces.append(announce)
        return count_with(
            [item["id"] for item in chunk], name="Twitch.tvari_n3ko"
        )

    engine._batch_process_detail = fake_batch
    result = asyncio.run(engine.deal_account_detail(1, sec_user_id="sec"))

    assert len(result.downloaded_video) == 16
    summaries = [line for line in engine.logger.lines if "共下载了" in line]
    assert summaries == [
        f"主播 Twitch.tvari_n3ko 共下载了：{_('视频')} 16 个。用时 0 秒"
    ]
    # 原版六行统计只报一次总数，不报每页数字
    assert "下载视频作品 16 个" in engine.logger.lines
    assert "跳过视频作品 0 个" in engine.logger.lines
    assert "下载图集作品 0 个" in engine.logger.lines
    assert announces == [True, False]


def test_download_all_reports_each_and_grand_total():
    engine = make_engine()
    results = {
        "sec-a": count_with(["1", "2"], skipped=["3"], name="甲"),
        "sec-b": count_with(["4"], failed=["5"], name="乙"),
    }

    async def fake_deal(index, sec_user_id, **kwargs):
        result = results[sec_user_id]
        engine.downloader.statistics_count(
            result, label=f"主播 {result.author_name}"
        )
        return result

    engine.deal_account_detail = fake_deal
    asyncio.run(engine.account_detail_handle(["sec-a", "sec-b"]))

    lines = engine.logger.lines
    assert f"主播 甲 共下载了：{_('视频')} 2 个" in lines
    assert f"主播 乙 共下载了：{_('视频')} 1 个；没下成：{_('视频')} 1 个" in lines
    # 全部总计：六行统计 + 汇总行，用时带在汇总行后面
    assert "下载视频作品 3 个" in lines
    assert "跳过视频作品 1 个" in lines
    assert any(
        line.startswith(f"全部账号 共下载了：{_('视频')} 3 个；没下成：")
        and "用时" in line
        for line in lines
    )
    assert not any("程序共处理" in line for line in lines)


def test_single_account_no_duplicate_grand_total():
    engine = make_engine()

    async def fake_deal(index, sec_user_id, **kwargs):
        return count_with(["1"], name="甲")

    engine.deal_account_detail = fake_deal
    asyncio.run(engine.account_detail_handle(["sec-a"]))
    assert not any("全部账号 共下载了" in line for line in engine.logger.lines)


def test_batch_processing_failed_and_no_per_page_report(tmp_path):
    downloader = Downloader.__new__(Downloader)
    downloader.log = FakeLogger()
    downloader.album_threshold = 2
    downloader.live_folder_music = True
    downloader.video_root_mode = True
    downloader.folder_mode = False
    downloader.desc_length = 64
    downloader.generate_work_name = lambda item: f"name-{item['id']}"
    downloader.deal_folder_path = lambda root, name, folder_mode, **kw: (
        tmp_path / name,
        tmp_path / name,
    )
    downloader.download_music = lambda **kw: None
    downloader.download_cover = lambda **kw: None
    downloader.general_progress_object = lambda: SimpleNamespace(
        __enter__=lambda s: s, __exit__=lambda s, *a: None
    )

    async def is_downloaded(id_):
        return False

    downloader.is_downloaded = is_downloaded

    async def download_video(tasks, name, id_, item, skipped, **kw):
        if id_ == "2":
            skipped.add(id_)
            return
        tasks.append(
            (
                "url",
                tmp_path / name,
                tmp_path / name,
                f"【视频】{name}",
                id_,
                "mp4",
            )
        )

    downloader.download_video = download_video

    async def chart(tasks, count, progress, **kw):
        # 只有 1 号真下载成功，3 号失败
        count.downloaded_video.add("1")

    downloader.downloader_chart = chart

    async def record(tasks, authors):
        pass

    downloader._Downloader__record_completed_works = record

    data = [
        {
            "id": str(i),
            "desc": "x",
            "type": _("视频"),
            "downloads": "url",
            "nickname": "甲",
            "uid": "u",
            "sec_uid": "sec",
        }
        for i in (1, 2, 3)
    ]
    count = asyncio.run(
        downloader.batch_processing(data, tmp_path, report=False)
    )
    assert count.downloaded_video == {"1"}
    assert count.skipped_video == {"2"}
    assert count.failed_video == {"3"}
    # 分页批次不报数，汇总由整个账号统一报
    assert not any("下载视频作品" in line for line in downloader.log.lines)


def test_info_quiet_suppresses_brief_failure():
    for quiet, expected in ((True, []), (False, [_("获取{text}失败").format(text=_("账号简略"))])):
        info = InfoTikTok.__new__(InfoTikTok)
        info.log = FakeLogger()
        info.text = _("账号简略")
        info.quiet = quiet
        info.response = []
        info.check_response({})
        assert info.log.lines == expected


def test_template_run_single_quiet_suppresses_failure():
    for quiet, expected in ((True, []), (False, [_("获取{self_text}数据失败").format(self_text=_("账号简略"))])):
        api = APITikTok.__new__(APITikTok)
        api.log = FakeLogger()
        api.text = _("账号简略")
        api.quiet = quiet
        api.api = "https://www.tiktok.com/api/user/detail/"

        async def request_data(*args, **kwargs):
            return None

        api.request_data = request_data
        asyncio.run(
            api.run_single(
                "", params=lambda: {"a": 1}, data=lambda: {"b": 1}
            )
        )
        assert api.log.lines == expected
