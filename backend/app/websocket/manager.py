from collections import defaultdict
import json
from typing import Any, Dict, Set
import uuid

from fastapi import WebSocket


class ConnectionManager:
    """Manages active WebSocket connections keyed by user UUID string."""

    def __init__(self) -> None:
        self._connections: Dict[str, Set[WebSocket]] = defaultdict(set)

    async def connect(self, user_id: uuid.UUID, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections[str(user_id)].add(websocket)

    def disconnect(self, user_id: uuid.UUID, websocket: WebSocket) -> None:
        key = str(user_id)
        if key in self._connections:
            self._connections[key].discard(websocket)
            if not self._connections[key]:
                del self._connections[key]

    async def send_to_user(self, user_id: uuid.UUID, payload: dict[str, Any]) -> None:
        key = str(user_id)
        sockets = list(self._connections.get(key, set()))
        if not sockets:
            return
        message = json.dumps(payload, default=str)
        dead: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def broadcast_to_users(self, user_ids: list[uuid.UUID], payload: dict[str, Any]) -> None:
        for uid in set(user_ids):
            await self.send_to_user(uid, payload)


ws_manager = ConnectionManager()
