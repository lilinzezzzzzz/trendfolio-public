import asyncio

from fastapi import APIRouter, Request, Response

from app.schemas.chat import ChatMessage, ChatReply
from app.services.chat import ChatServiceDep

router = APIRouter(tags=["chat"])


async def wait_for_chat_reply(
    request: Request,
    reply: asyncio.Task[ChatReply],
) -> ChatReply | Response:
    # 请求体已被 FastAPI 读完，下一个接收事件是浏览器断开连接。
    disconnect = asyncio.create_task(request.receive())
    try:
        await asyncio.wait((disconnect, reply), return_when=asyncio.FIRST_COMPLETED)
        if reply.done():
            return reply.result()
        return Response(status_code=499)
    finally:
        for task in (reply, disconnect):
            if not task.done():
                task.cancel()
        await asyncio.gather(reply, disconnect, return_exceptions=True)


@router.post("/chat/messages", response_model=ChatReply)
async def send_chat_message(
    request: Request,
    payload: ChatMessage,
    service: ChatServiceDep,
) -> ChatReply | Response:
    return await wait_for_chat_reply(request, asyncio.create_task(service.send(payload)))
