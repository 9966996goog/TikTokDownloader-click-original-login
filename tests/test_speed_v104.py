# -*- coding: utf-8 -*-
"""v1.0.4 速度与报数测试。

用户实测：账号 425 个文件全下载了，报数却对不上；
重跑全跳过时程序卡、检查已存在慢。跳过判断改走内存
集合（下载记录一次读入、已有文件一次扫入），425 个
全跳过要秒级，汇总报 425。
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.downloader.download import Downloader
from src.interface.account_tiktok import AccountTikTok
from src.manager.recorder import DownloadRecorder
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


class FakeDatabase:
    def __init__(self, ids):
        self.ids = set(ids)
        self.all_calls = 0
        self.has_calls = 0

    async def all_download_ids(self):
        self.all_calls += 1
        return set(self.ids)

    async def has_download_data(self, id_):
        self.has_calls += 1
        return str(id_) in self.ids

    async def write_download_data(self, id_, *args):
        self.ids.add(str(id_))

    async def delete_download_data(self, id_):
        self.ids.discard(str(id_))

    async def delete_all_download_data(self):
        self.ids.clear()


def make_downloader(tmp_path, recorder):
    downloader = Downloader.__new__(Downloader)
    downloader.log = FakeLogger()
    downloader.album_threshold = 2
    downloader.live_folder_music = True
    downloader.video_root_mode = True
    downloader.folder_mode = False
    downloader.desc_length = 64
    downloader.cache = tmp_path
    downloader.recorder = recorder
    downloader.missing_404_files = set()
    downloader.suppressed_missing_files = set()
    downloader.forbidden_works = set()
    downloader.record_source = "账号作品"
    downloader.generate_work_name = lambda item: f"name-{item['id']}"
    downloader.download_music = lambda **kw: None
    downloader.download_cover = lambda **kw: None
    class FakeProgress:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    downloader.general_progress_object = FakeProgress
    downloader.refresh_existing()
    return downloader


def test_425_all_skipped_fast_and_count_matches(tmp_path):
    ids = [str(1000 + i) for i in range(425)]
    for id_ in ids:
        (tmp_path / f"name-{id_}_1.mp4").write_bytes(b"x")
    database = FakeDatabase(ids)
    recorder = DownloadRecorder(database, True, SimpleNamespace())
    downloader = make_downloader(tmp_path, recorder)
    data = [
        {
            "id": id_,
            "desc": "x",
            "type": _("视频"),
            "downloads": "url",
            "nickname": "甲",
            "uid": "u",
            "sec_uid": "sec",
        }
        for id_ in ids
    ]
    start = time.monotonic()
    # 分页边找边下：35 个一页，共 13 页，计数合并
    totals = Downloader.new_count()
    for offset in range(0, len(data), 35):
        count = asyncio.run(
            downloader.batch_processing(
                data[offset : offset + 35], tmp_path, report=False
            )
        )
        Downloader.merge_count(totals, count)
    elapsed = time.monotonic() - start
    assert elapsed < 5, f"425 个全跳过太慢：{elapsed:.1f} 秒"
    assert len(totals.skipped_video) == 425
    assert not totals.downloaded_video
    assert not totals.failed_video
    # 下载记录只读一次，之后查内存集合，不逐个查库
    assert database.all_calls == 1
    assert database.has_calls == 0
    # 中间页不刷屏报数、不逐条报跳过
    assert downloader.log.lines == []
    downloader.statistics_count(totals, label="主播 甲")
    assert downloader.log.lines == [
        "下载视频作品 0 个",
        "跳过视频作品 425 个",
        "下载图集作品 0 个",
        "跳过图集作品 0 个",
        "下载实况作品 0 个",
        "跳过实况作品 0 个",
        f"主播 甲 共下载了：{_('视频')} 0 个、{_('图集')} 0 个、"
        f"{_('实况')} 0 个",
    ]


def test_recorder_cache_syncs_on_update_and_delete():
    database = FakeDatabase({"1", "2"})
    recorder = DownloadRecorder(database, True, SimpleNamespace())

    async def scenario():
        await recorder.preload()
        assert await recorder.has_id("1")
        await recorder.update_id("3")
        assert await recorder.has_id("3")
        await recorder.delete_id("1")
        assert not await recorder.has_id("1")
        await recorder.delete_ids("ALL")
        assert not await recorder.has_id("2")

    asyncio.run(scenario())
    assert database.has_calls == 0


def test_existing_files_scanned_once(tmp_path):
    (tmp_path / "a_1.mp4").write_bytes(b"x")
    sub = tmp_path / "2023-01-01-图集"
    sub.mkdir()
    (sub / "b_1.jpeg").write_bytes(b"x")
    downloader = make_downloader(
        tmp_path, DownloadRecorder(FakeDatabase(set()), True, SimpleNamespace())
    )
    downloader.prepare_existing(tmp_path)
    assert downloader.is_exists(tmp_path / "a_1.mp4")
    assert not downloader.is_exists(tmp_path / "missing_1.mp4")
    # 同名不同后缀也认（音乐 mp3 实际存成 m4a 的情况）
    assert downloader.file_exists_any_suffix(tmp_path / "a_1.mp3")
    assert downloader.file_exists_any_suffix(sub / "b_1.png")
    # 扫过之后新出现的文件，刷新前按集合判断（账号内不重扫），
    # 刷新后能认出来
    (tmp_path / "c_1.mp4").write_bytes(b"x")
    assert not downloader.is_exists(tmp_path / "c_1.mp4")
    downloader.refresh_existing()
    downloader.prepare_existing(tmp_path)
    assert downloader.is_exists(tmp_path / "c_1.mp4")


def test_page_size_35_with_fallback_to_16():
    # 每页多拿作品减少翻页等待；平台不接受时退回原版 16
    import inspect

    source = inspect.getsource(AccountTikTok.__init__)
    assert "count=35" in source
    batch_source = inspect.getsource(AccountTikTok.run_batch)
    assert "self.count = 16" in batch_source
