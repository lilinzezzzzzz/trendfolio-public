"""通达信 MAC K 线报文校验，供分钟线和日线采集共用。"""

from pytdxdata.models import SecurityBar
from pytdxdata.protocol.commands.mac import MacKlineCmd

PAGE_SIZE = 700  # MAC 协议单页上限，不作为可调业务参数。


class VerifiedKlineCommand(MacKlineCmd):
    """核对服务端报文身份与完整长度，再交给固定版本 SDK 解析。"""

    def parse_response(self, body: bytes) -> list[SecurityBar]:
        if len(body) < 33:
            raise ConnectionError("通达信返回空或截断的 K 线报文")
        market = int.from_bytes(body[:2], "little")
        code = body[2:24].split(b"\0", 1)[0].decode("ascii")
        if market != self.market or code != self.code:
            raise ValueError("通达信 K 线报文的市场或证券代码不匹配")
        count = int.from_bytes(body[27:29], "little")
        if count > PAGE_SIZE or len(body) < 33 + count * 36:
            raise ConnectionError("通达信 K 线报文数量或长度不完整")
        rows = super().parse_response(body)
        if len(rows) != count:
            raise ValueError("通达信 K 线报文包含无效交易日期")
        return rows
