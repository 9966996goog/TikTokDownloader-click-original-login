# -*- coding: utf-8 -*-
"""TikTok 主页链接解析（原版逻辑）：@主页链接/短链 -> secUid。"""

from re import compile
from typing import TYPE_CHECKING

from .requester import Requester

if TYPE_CHECKING:
    from src.config import Parameter

__all__ = ["ExtractorTikTok"]


class ExtractorTikTok:
    SEC_UID = compile(r'"verified":(?:false|true),"secUid":"([a-zA-Z0-9_-]+)"')
    account_link = compile(r"\S*?(https://www\.tiktok\.com/@[^\s/]+)\S*?")

    def __init__(self, params: "Parameter"):
        self.requester = Requester(
            params,
            params.client_tiktok,
            params.headers_tiktok,
        )

    async def run(self, text: str, type_="user", proxy: str = None) -> list[str]:
        if type_ != "user":
            return []
        text = await self.requester.run(text, proxy)
        return await self.user(text)

    async def user(self, urls: str) -> list[str]:
        link = self.extract_info(self.account_link, urls, 1)
        link = [await self.get_html_data(i, self.SEC_UID) for i in link]
        return [i for i in link if i]

    async def get_html_data(self, url: str, pattern, index=1) -> str:
        html = await self.requester.request_url(url, "text")
        data = pattern.search(html or "")
        return data.group(index) if data else ""

    @staticmethod
    def extract_info(pattern, urls: str, index=1) -> list[str]:
        result = pattern.finditer(urls or "")
        return [i for i in (i.group(index) for i in result) if i]
