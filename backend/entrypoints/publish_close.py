"""量价日终报告的内部发布入口，不加载应用配置或启动数据库。"""

import argparse
import asyncio
from pathlib import Path

from app.infrastructure.volume_price.report_archive import publish_close_report


def main() -> int:
    parser = argparse.ArgumentParser(description="复核量价证据并发布日终报告")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("main_hash")
    parser.add_argument("extra_hash")
    parser.add_argument("snapshot")
    args = parser.parse_args()
    try:
        asyncio.run(
            publish_close_report(
                args.source, args.output, args.main_hash, args.extra_hash, args.snapshot
            )
        )
    except BlockingIOError:
        parser.exit(1, "归档正在更新，请稍后重新生成报告\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
