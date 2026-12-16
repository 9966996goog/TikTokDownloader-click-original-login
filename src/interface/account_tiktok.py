from typing import TYPE_CHECKING, Callable, Coroutine, Type, Union

from src.interface.account import Account
from src.interface.template import APITikTok

if TYPE_CHECKING:
    from src.config import Parameter


# 每页拿 35 个作品（原版 16 个）：翻页次数少一半多，
# 每页之间的防风控等待总时长跟着少；请求频率不变
class AccountTikTok(
    Account,
    APITikTok,
):
    post_api = f"{APITikTok.domain}api/post/item_list/"
    favorite_api = f"{APITikTok.domain}api/favorite/item_list/"

    def __init__(
        self,
        params: "Parameter",
        cookie: str = "",
        proxy: str | None = None,
        sec_user_id: str = ...,
        tab="post",
        earliest: str | float | int = "",
        latest: str | float | int = "",
        pages: int = None,
        cursor=0,
        count=35,
        *args,
        **kwargs,
    ):
        super().__init__(
            params,
            cookie,
            proxy,
            sec_user_id,
            tab,
            earliest,
            latest,
            pages,
            cursor,
            count,
            *args,
            **kwargs,
        )

    async def run(
        self,
        referer: str = None,
        single_page=False,
        data_key: str = "itemList",
        error_text="",
        cursor="cursor",
        has_more="hasMore",
        params: Callable = lambda: {},
        data: Callable = lambda: {},
        method="GET",
        headers: dict = None,
        *args,
        **kwargs,
    ):
        self.set_referer(referer)
        match single_page:
            case True:
                await self.run_single(
                    data_key,
                    error_text=error_text,
                    cursor=cursor,
                    has_more=has_more,
                    params=params,
                    data=data,
                    method=method,
                    headers=headers,
                    *args,
                    **kwargs,
                )
                return self.response
            case False:
                await self.run_batch(
                    data_key,
                    error_text=error_text,
                    cursor=cursor,
                    has_more=has_more,
                    params=params,
                    data=data,
                    method=method,
                    headers=headers,
                    *args,
                    **kwargs,
                )
                return self.response, self.earliest, self.latest
        raise ValueError

    async def run_batch(
        self,
        data_key: str = "itemList",
        error_text="",
        cursor="cursor",
        has_more="hasMore",
        params: Callable = lambda: {},
        data: Callable = lambda: {},
        method="GET",
        headers: dict = None,
        callback: Type[Coroutine] = None,
        *args,
        **kwargs,
    ):
        await super().run_batch(
            data_key=data_key,
            error_text=error_text,
            cursor=cursor,
            has_more=has_more,
            params=params,
            data=data,
            method=method,
            headers=headers,
            callback=callback,
            *args,
            **kwargs,
        )
        if not self.response and self.count != 16:
            # 每页多拿作品（35）是为减少翻页次数和总等待；
            # 万一平台不接受这个数量导致一页都拿不到，
            # 退回原版每页 16 个再拉一次，不让用户白等
            self.count = 16
            self.cursor = 0
            self.finished = False
            await super().run_batch(
                data_key=data_key,
                error_text=error_text,
                cursor=cursor,
                has_more=has_more,
                params=params,
                data=data,
                method=method,
                headers=headers,
                callback=callback,
                *args,
                **kwargs,
            )

    def generate_favorite_params(self) -> dict:
        return self.generate_post_params()

    def generate_post_params(self) -> dict:
        return self.params | {
            "secUid": self.sec_user_id,
            "count": self.count,
            "cursor": self.cursor,
            "coverFormat": "2",
            "post_item_list_request_type": "0",
            "needPinnedItemIds": "true",
            "video_encoding": "dash",
        }


