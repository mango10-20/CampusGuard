"""WebSocket 路由（/ws?token=<jwt>）：只推消息，仅响应 ping 心跳（docs/04 §9）。"""

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.services import realtime

router = APIRouter(tags=["ws"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str | None = Query(default=None)):
    """握手鉴权：无效/过期/停用/删除账号 accept 后以 4401 关闭；有效则注册连接并回 pong。"""
    user_id = realtime.authenticate_ws_token(token)
    await websocket.accept()
    if user_id is None:
        await websocket.close(code=4401)
        return
    await realtime.hub.register(websocket, user_id)
    try:
        while True:
            text = await websocket.receive_text()
            if text == "ping":
                await realtime.hub.send_text(websocket, "pong")
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        await realtime.hub.unregister(websocket, user_id)
