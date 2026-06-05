#!/bin/bash
cd "$(dirname "$0")"
if [ -f server.pid ]; then
  PID=$(cat server.pid)
  if ps -p "$PID" > /dev/null 2>&1; then
    echo "Stopping server (PID $PID)..."
    kill "$PID" 2>/dev/null || true
    sleep 1
    kill -9 "$PID" 2>/dev/null || true
  fi
  rm -f server.pid
fi
# Also catch any stray
pkill -f 'uvicorn main:app' 2>/dev/null || true
echo "Server stopped."