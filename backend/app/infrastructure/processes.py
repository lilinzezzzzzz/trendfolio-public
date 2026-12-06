"""异步行情子进程边界；超时和取消均等待清理，不重新发起采集。"""

import asyncio
from collections.abc import Sequence
from subprocess import CompletedProcess


async def run_provider(command: Sequence[str], timeout: float) -> CompletedProcess[str]:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        try:
            if process.returncode is None:
                process.kill()
        except ProcessLookupError:
            pass
        await process.wait()
        raise
    if len(stdout) + len(stderr) > 8_000_000:
        raise ValueError("行情进程输出超过8MB，停止解析")
    assert process.returncode is not None
    return CompletedProcess(command, process.returncode, stdout.decode(), stderr.decode())
