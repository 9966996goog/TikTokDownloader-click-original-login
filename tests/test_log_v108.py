# -*- coding: utf-8 -*-
"""v1.0.8 日志测试：从 v1.0.4 基准改，只留原版六行统计
和最后汇总行绿色，其他日志一律默认色。
"""

import queue
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import main_click
from src.downloader.download import Downloader
from src.translation import _


class FakeLogger:
    def __init__(self):
        self.entries = []

    @property
    def lines(self):
        return [text for text, _green in self.entries]

    def info(self, message, *args, **kwargs):
        self.entries.append((str(message), bool(kwargs.get("green"))))

    def warning(self, message, *args, **kwargs):
        self.entries.append((str(message), bool(kwargs.get("green"))))

    def error(self, message, *args, **kwargs):
        self.entries.append((str(message), bool(kwargs.get("green"))))


def make_downloader():
    downloader = Downloader.__new__(Downloader)
    downloader.log = FakeLogger()
    return downloader


def test_six_lines_and_summary_are_the_only_green():
    downloader = make_downloader()
    count = Downloader.new_count()
    count.downloaded_video.update(str(i) for i in range(30))
    count.skipped_video.update({"a", "b"})
    count.downloaded_image.add("c")
    count.failed_live.add("d")
    downloader.statistics_count(count, label="主播 ケーキちゃん", elapsed=23)
    assert downloader.log.entries == [
        ("下载视频作品 30 个", True),
        ("跳过视频作品 2 个", True),
        ("下载图集作品 1 个", True),
        ("跳过图集作品 0 个", True),
        ("下载实况作品 0 个", True),
        ("跳过实况作品 0 个", True),
        (
            f"主播 ケーキちゃん 共下载了：{_('视频')} 30 个、"
            f"{_('图集')} 1 个；没下成：{_('实况')} 1 个。用时 23 秒",
            True,
        ),
    ]


def test_425_all_skipped_counts_match():
    downloader = make_downloader()
    count = Downloader.new_count()
    count.skipped_video.update(str(i) for i in range(425))
    downloader.statistics_count(count, label="主播 甲", elapsed=65)
    lines = downloader.log.lines
    assert "跳过视频作品 425 个" in lines
    assert "下载视频作品 0 个" in lines
    assert lines[-1].endswith("用时 1 分 5 秒")
    assert all(green for _text, green in downloader.log.entries)


def test_other_logs_have_no_color():
    core = main_click.ClickCore.__new__(main_click.ClickCore)
    core.events = queue.Queue()
    console = main_click.GuiConsole(core)
    console.print("【视频】某文件 文件下载成功")
    console.info("正在获取账号发布作品数据")
    console.warning("响应码异常")
    console.error("出错了")
    console.print("下载视频作品 30 个", green=True)
    core.log("准备好了")
    core.log("主播 甲 共下载了：视频 30 个", green=True)
    events = []
    while not core.events.empty():
        events.append(core.events.get_nowait())
    kinds = [kind for kind, _payload in events]
    assert kinds == [
        "log", "log", "log", "log", "log_green", "log", "log_green",
    ]


def test_green_readable_in_dark_and_light():
    assert main_click.THEMES[True]["log_green"] == "#4ADE80"
    assert main_click.THEMES[False]["log_green"] == "#15803D"
    assert main_click.BUILD_LABEL == "v1.0.8"


def test_no_other_log_colors_left_in_source():
    source = (
        Path(__file__).resolve().parent.parent
        / "src" / "application" / "main_click.py"
    ).read_text(encoding="utf-8")
    assert source.count('tag_configure("log_') == 1
    assert "log_green" in source
    for marker in ("log_purple", "log_brown", "log_gray", "log_summary"):
        assert marker not in source
