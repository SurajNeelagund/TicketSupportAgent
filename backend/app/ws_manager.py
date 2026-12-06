from collections import defaultdict
from fastapi import WebSocket


class ConnectionManager:
    """Manages real-time WebSocket connections for customers and human agents."""

    def __init__(self) -> None:
        self.customer_sockets: dict[str, set[WebSocket]] = defaultdict(set)
        self.agent_sockets: set[WebSocket] = set()

    async def connect_customer(self, conversation_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.customer_sockets[conversation_id].add(websocket)

    def disconnect_customer(self, conversation_id: str, websocket: WebSocket) -> None:
        self.customer_sockets[conversation_id].discard(websocket)
        if not self.customer_sockets[conversation_id]:
            self.customer_sockets.pop(conversation_id, None)

    async def connect_agent(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.agent_sockets.add(websocket)

    def disconnect_agent(self, websocket: WebSocket) -> None:
        self.agent_sockets.discard(websocket)

    async def broadcast_to_conversation(self, conversation_id: str, payload: dict) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.customer_sockets.get(conversation_id, set())):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_customer(conversation_id, ws)

    async def broadcast_to_agents(self, payload: dict) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.agent_sockets):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_agent(ws)


ws_manager = ConnectionManager()
