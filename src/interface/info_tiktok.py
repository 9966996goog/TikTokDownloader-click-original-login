from typing import TYPE_CHECKING, Union

from src.interface.template import APITikTok
from src.translation import _

if TYPE_CHECKING:
    from src.config import Parameter


class InfoTikTok(APITikTok):
    def __init__(
        self,
        params: "Parameter",
        cookie: str = "",
        proxy: str | None = None,
        unique_id: Union[str] = "",
        sec_user_id: Union[str] = "",
        quiet: bool = False,
        *args,
        **kwargs,
    ):
        super().__init__(params, cookie, proxy, *args, **kwargs)
        # 只是补昵称/兜底查账号时用：拿不到不影响下载，
        # 不要报“获取账号简略失败”吓用户
        self.quiet = quiet
        self.api = f"{self.domain}api/user/detail/"
        self.unique_id = unique_id
        self.sec_user_id = sec_user_id
        self.text = _("账号简略")

    async def run(
        self,
        # first=True,
        *args,
        **kwargs,
    ) -> dict | list[dict]:
        self.set_referer()
        await self.run_single()
        return self.response[0] if self.response else {}

    async def run_single(
        self,
        *args,
        **kwargs,
    ):
        await super().run_single(
            "",
        )

    def check_response(
        self,
        data_dict: dict,
        *args,
        **kwargs,
    ):
        if d := data_dict.get("userInfo"):
            self.append_response(d)
        elif not getattr(self, "quiet", False):
            self.log.warning(_("获取{text}失败").format(text=self.text))

    def append_response(
        self,
        data: dict,
        *args,
        **kwargs,
    ) -> None:
        self.response.append(data)

    def generate_params(
        self,
    ) -> dict:
        return self.params | {
            "abTestVersion": "[object Object]",
            "appType": "m",
            "secUid": self.sec_user_id,
            "uniqueId": self.unique_id,
            "user": "[object Object]",
        }


