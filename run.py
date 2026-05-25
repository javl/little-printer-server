import os
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "server.main:app",
        host="0.0.0.0",
        port=8000,
        reload=os.getenv("DEBUG", "").lower() in ("1", "true"),
        ws_ping_interval=None,
        ws_ping_timeout=None,
    )
