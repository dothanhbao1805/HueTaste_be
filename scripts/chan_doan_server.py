"""Chạy một tiến trình Uvicorn, không reload, để xác định tín hiệu dừng."""

import logging
import signal

import uvicorn

logger = logging.getLogger("uvicorn.error")


class DiagnosticServer(uvicorn.Server):
    stop_signal = None

    def handle_exit(self, sig, frame):
        if self.stop_signal is None:
            self.stop_signal = signal.Signals(sig).name
        super().handle_exit(sig, frame)

    async def shutdown(self, sockets=None):
        logger.warning("Shutdown signal: %s", self.stop_signal or "none")
        for connection in self.server_state.connections.copy():
            cycle = getattr(connection, "cycle", None)
            if cycle is not None and not cycle.response_complete:
                # Chỉ ghi mẫu đường dẫn, bỏ qua tham số và thông tin xác thực.
                route = cycle.scope.get("route")
                logger.warning("Pending request: %s", getattr(route, "path", "unknown"))
        await super().shutdown(sockets=sockets)


if __name__ == "__main__":
    DiagnosticServer(
        uvicorn.Config("app.main:app", host="0.0.0.0", port=8000, timeout_graceful_shutdown=5)
    ).run()
