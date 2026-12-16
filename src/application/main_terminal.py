# -*- coding: utf-8 -*-
"""TikTok 账号作品批量下载引擎（原版 TikTokDownloader 5.8 逻辑）。

只保留账号作品一条路：解析主页链接、拉作品列表、提取、
下载。拉列表时边找边下：每拿到一页就把这一页交给下载，
不用等全部页拉完；下载并发、跳过已下载、失败重试、命名
和画质全部沿用原版。没有直播、合集、文本文档读等入口。
"""

import asyncio
from datetime import date
from time import time
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ..custom import suspend
from ..downloader import Downloader
from ..tools import DownloaderError
from ..extract import Extractor
from ..interface import API, AccountTikTok, InfoTikTok
from ..link import ExtractorTikTok
from ..manager import Cache
from ..storage import RecordManager
from ..translation import _

if TYPE_CHECKING:
    from ..config import Parameter
    from ..manager import Database

__all__ = ["TikTok"]


class TikTok:
    def __init__(
        self,
        parameter: "Parameter",
        database: "Database",
        server_mode: bool = False,
    ):
        self.parameter = parameter
        self.database = database
        self.console = parameter.console
        self.logger = parameter.logger
        API.init_progress_object(server_mode)
        self.links_tiktok = ExtractorTikTok(parameter)
        self.downloader = Downloader(parameter, server_mode)
        self.extractor = Extractor(parameter)
        self.record = RecordManager()
        self.settings = parameter.settings
        self.accounts_tiktok = parameter.accounts_urls_tiktok
        self.running = True
        self.ffmpeg = parameter.ffmpeg.state
        self.cache = Cache(
            parameter,
            self.database,
            "mark" in parameter.name_format,
            "nickname" in parameter.name_format,
        )

    def _summarize(self, count: SimpleNamespace, totals=None) -> None:
        # 多个账号时最后再报全部总计（六行统计+汇总行，绿色）；
        # 单个账号上面已经报过这个账号的总数，不重复报一遍。
        # 不再报「程序共处理…成功 1 个」那种看不懂的话。
        if totals is not None and count.success + count.failed > 1:
            self.downloader.statistics_count(
                totals,
                label=_("全部账号"),
                elapsed=time() - count.time,
            )
        if count.failed:
            self.logger.info(
                _("{count} 个账号没处理成，看上面提示。").format(
                    count=count.failed
                )
            )

    async def account_detail_batch_tiktok(self) -> None:
        accounts = self.accounts_tiktok
        count = SimpleNamespace(time=time(), success=0, failed=0)
        self.logger.info(
            _("共有 {count} 个账号的作品等待下载").format(count=len(accounts))
        )
        totals = Downloader.new_count()
        for index, data in enumerate(accounts, start=1):
            sec_user_id = await self.check_sec_user_id(data.url, True)
            if not sec_user_id:
                self.logger.warning(
                    _("保存账号 {url} 没认出主页链接").format(url=data.url)
                )
                count.failed += 1
                continue
            result = await self.deal_account_detail(
                index,
                **vars(data),
                sec_user_id=sec_user_id,
            )
            if not result:
                count.failed += 1
                continue
            Downloader.merge_count(totals, result)
            count.success += 1
            if index != len(accounts):
                await suspend(index, self.console)
        self._summarize(count, totals)

    async def account_detail_handle(self, links: list[str]) -> None:
        count = SimpleNamespace(time=time(), success=0, failed=0)
        totals = Downloader.new_count()
        for index, sec_user_id in enumerate(links, start=1):
            result = await self.deal_account_detail(
                index, sec_user_id=sec_user_id
            )
            if not result:
                count.failed += 1
                continue
            Downloader.merge_count(totals, result)
            count.success += 1
            if index != len(links):
                await suspend(index, self.console)
        self._summarize(count, totals)

    async def check_sec_user_id(self, url: str, tiktok: bool = True) -> str:
        links = await self.links_tiktok.run(
            url, "user", proxy=getattr(self.parameter, "proxy_tiktok", None)
        )
        return links[0] if links else ""

    async def get_user_info_data(
        self,
        tiktok: bool = True,
        cookie: str = None,
        proxy: str = None,
        unique_id: str = "",
        sec_user_id: str = "",
        quiet: bool = False,
    ):
        return await InfoTikTok(
            self.parameter,
            cookie,
            proxy or getattr(self.parameter, "proxy_tiktok", None),
            unique_id,
            sec_user_id,
            quiet=quiet,
        ).run()

    async def deal_account_detail(
        self,
        index: int,
        sec_user_id: str,
        mark: str = "",
        tab: str = "post",
        earliest: str = "",
        latest: str = "",
        pages: int = None,
        cookie: str = None,
        proxy: str = None,
        **kwargs,
    ):
        started = time()
        self.logger.info(
            _("开始处理第 {index} 个账号").format(index=index)
            if index
            else _("开始处理账号")
        )
        # 不再下载前先查一次账号简略：主播名字作品数据里就有，
        # 多查一次既拖慢开始（还要等数据接口间隔），查不到还会
        # 报一句跟下载无关的失败。只有作品数据里认不出主播时，
        # 才在 _batch_process_detail 里兜底查一次。
        # 新账号开始前刷新内存集合：下载记录重新读一次、
        # 已有文件集合清掉重扫，避免用户刚删了文件/记录
        # 程序还按旧集合跳过
        recorder = getattr(self.downloader, "recorder", None)
        if recorder is not None and hasattr(recorder, "preload"):
            await recorder.preload(force=True)
        if hasattr(self.downloader, "refresh_existing"):
            self.downloader.refresh_existing()
        account = AccountTikTok(
            self.parameter,
            cookie,
            proxy or getattr(self.parameter, "proxy_tiktok", None),
            sec_user_id,
            tab or "post",
            earliest,
            latest,
            pages,
        )
        # 边找边下：每拉到一页就把这一页排进下载队列，
        # 拉下一页和下载这一页同时进行，第一批立刻开下。
        queue: asyncio.Queue = asyncio.Queue()
        seen = 0
        totals = Downloader.new_count()
        author_name = ""

        async def on_page() -> None:
            nonlocal seen
            await account.early_stop()
            chunk = account.response[seen:]
            seen = len(account.response)
            if chunk:
                await queue.put(list(chunk))

        async def consume() -> None:
            nonlocal author_name
            first = True
            while True:
                chunk = await queue.get()
                if chunk is None:
                    return
                result = await self._batch_process_detail(
                    chunk,
                    tiktok=True,
                    mark=mark,
                    user_id=sec_user_id,
                    mode=tab or "post",
                    earliest=account.earliest,
                    latest=account.latest,
                    announce=first,
                    cookie=cookie,
                    proxy=proxy,
                )
                first = False
                if result:
                    Downloader.merge_count(totals, result)
                    author_name = author_name or getattr(
                        result, "author_name", ""
                    )

        consumer = asyncio.create_task(consume())
        try:
            await account.run(callback=on_page)
        except BaseException:
            consumer.cancel()
            raise
        await queue.put(None)
        await consumer
        if not seen:
            self.logger.info(
                _("这个账号没拿到作品，检查一下代理和 Cookie 再试。")
            )
            return None
        # 整个账号只报一次总数：每一页的计数已经合并，
        # 不再出现先报 13 个、最后只报最后一页 3 个
        label = f"主播 {author_name}" if author_name else "主播"
        self.downloader.statistics_count(
            totals, label=label, elapsed=time() - started
        )
        return totals

    async def _batch_process_detail(
        self,
        data: list[dict],
        tiktok: bool = True,
        info: dict = None,
        mode: str = "post",
        mark: str = "",
        user_id: str = "",
        earliest: date = None,
        latest: date = None,
        announce: bool = True,
        cookie: str = "",
        proxy: str = None,
    ):
        try:
            id_, name, mark = self.extractor.preprocessing_data(
                info or data,
                tiktok,
                mode,
                mark,
                user_id,
                "",
                "",
                "",
                "",
            )
        except DownloaderError:
            id_ = name = mark = ""
        if not all((id_, name, mark)) and not info:
            # 作品数据里认不出主播（比如这一页全是合拍/转载），
            # 才兜底查一次账号简略；查不到也不报内部失败
            info = await self.get_user_info_data(
                True, cookie, proxy, sec_user_id=user_id, quiet=True
            )
            if info:
                try:
                    id_, name, mark = self.extractor.preprocessing_data(
                        info,
                        tiktok,
                        mode,
                        mark,
                        user_id,
                        "",
                        "",
                        "",
                        "",
                    )
                except DownloaderError:
                    id_ = name = mark = ""
        if not all((id_, name, mark)):
            self.logger.error(_("提取账号信息发生错误！"))
            return None
        if announce:
            self.logger.info(f"主播：{name or mark}")
        prefix = "UID"
        suffix = _("发布作品")
        old_mark = (
            f"{m['MARK']}_{suffix}"
            if (m := await self.cache.has_cache(id_))
            else None
        )
        root, params, logger = self.record.run(self.parameter)
        async with logger(
            root,
            name=f"{prefix}{id_}_{mark}_{suffix}",
            old=old_mark,
            console=self.console,
            **params,
        ) as recorder:
            extracted = await self.extractor.run(
                data,
                recorder,
                type_="batch",
                tiktok=tiktok,
                name=name,
                mark=mark,
                earliest=earliest or date(2016, 9, 20),
                latest=latest or date.today(),
                same=True,
            )
        await self.cache.update_cache(
            self.parameter.folder_mode,
            prefix,
            suffix,
            id_,
            name,
            mark,
        )
        count = await self.download_detail_batch(
            extracted,
            tiktok=tiktok,
            mode=mode,
            mark=mark,
            user_id=id_,
            user_name=name,
            announce=announce,
        )
        count.author_name = name or mark
        return count

    async def download_detail_batch(
        self,
        data: list[dict],
        type_: str = "batch",
        tiktok: bool = True,
        mode: str = "post",
        mark: str = "",
        user_id: str = "",
        user_name: str = "",
        announce: bool = True,
    ):
        self.downloader.record_source = _("账号作品")
        # 分页计数不在这里报，整个账号下完合并成总数再报
        return await self.downloader.run(
            data,
            type_,
            tiktok,
            report=False,
            announce=announce,
            mode=mode,
            mark=mark,
            user_id=user_id,
            user_name=user_name,
        )
