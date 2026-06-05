#!/bin/bash
# Start the Video to MP3 extractor
cd "$(dirname "$0")"

DAEMON=0
if [[ "$1" == "--daemon" || "$1" == "-d" ]]; then
  DAEMON=1
fi

echo "🎬 Starting Video → MP3 Extractor..."
echo "   Access at: http://localhost:6789"
echo ""

if [ $DAEMON -eq 1 ]; then
  # Daemon mode (nohup + pid)
  if [ -f server.pid ] && ps -p "$(cat server.pid)" > /dev/null 2>&1; then
    echo "Server already running (PID $(cat server.pid)). Use ./stop.sh first."
    exit 1
  fi
  nohup python3 -m uvicorn main:app --host 0.0.0.0 --port 6789 --log-level info > server.log 2>&1 &
  echo $! > server.pid
  sleep 2
  echo "Running in background. PID: $(cat server.pid)"
  echo "Logs: tail -f server.log"
  echo "Stop:  ./stop.sh"
else
  # Foreground (for dev / docker)
  exec python3 -m uvicorn main:app --host 0.0.0.0 --port 6789 --log-level info
fi