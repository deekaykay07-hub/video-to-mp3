# Video → MP3

[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

A clean, modern web app that extracts audio from video files and serves them as ready-to-download high-quality MP3s.

**DK APPS**

## Features

- 🎥 **Drag & drop** video upload (MP4, MOV, AVI, MKV, WEBM, and more)
- 🔊 **High-quality MP3** extraction using FFmpeg (libmp3lame, ~190kbps VBR)
- ⬇️ Prominent **"DOWNLOAD MP3"** button with correct filename
- 🧹 Automatic cleanup of uploaded videos and old MP3s (after ~2 hours)
- 📦 Max 200 MB upload size (configurable)
- 📱 Responsive, beautiful Tailwind UI with no build step
- ⚡ FastAPI + Uvicorn backend

## Prerequisites

- Python 3.10+
- FFmpeg (with libmp3lame)
- pip

### Install FFmpeg

**Ubuntu / Debian:**
```bash
sudo apt update
sudo apt install -y ffmpeg
```

**macOS:**
```bash
brew install ffmpeg
```

**Windows:**
Download from https://ffmpeg.org/ or use `winget install ffmpeg`

## Installation

```bash
git clone https://github.com/deekaykay07-hub/video-to-mp3.git
cd video-to-mp3

# Create virtual environment (recommended)
python3 -m venv .venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

## Usage

### Run locally (development)

```bash
python3 -m uvicorn main:app --host 0.0.0.0 --port 6789 --reload
```

Then open http://localhost:6789

### Using the helper scripts

```bash
# Foreground (good for dev)
./run.sh

# Background (production-like)
./run.sh --daemon
```

Stop with:

```bash
./stop.sh
```

## Deployment

### Systemd (recommended on Linux VPS)

Create `/etc/systemd/system/video-mp3.service`:

```ini
[Unit]
Description=Video to MP3 Audio Extractor
After=network.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/path/to/video-to-mp3
ExecStart=/path/to/your/venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 6789 --log-level info
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now video-mp3
sudo systemctl status video-mp3
```

### Docker (coming soon)

A Dockerfile is planned. For now you can run with the systemd or nohup method above.

### Reverse Proxy (Nginx example)

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:6789;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

Don't forget to set up HTTPS with Let's Encrypt.

## API

| Method | Endpoint              | Description                              |
|--------|-----------------------|------------------------------------------|
| GET    | `/`                   | Web UI                                   |
| POST   | `/extract`            | Upload video file → returns JSON with `download_url` |
| GET    | `/download/{job_id}`  | Download the extracted MP3               |
| GET    | `/status/{job_id}`    | Check status of a job                    |

## Configuration

Edit `main.py` to change:

- `MAX_FILE_SIZE`
- `CLEANUP_AFTER_HOURS`
- Port / host in `run.sh` or uvicorn command

## Tech Stack

- **Backend**: FastAPI + Uvicorn + Starlette
- **Audio processing**: FFmpeg (`libmp3lame`)
- **Frontend**: Vanilla JS + Tailwind CSS (via CDN)
- **No JavaScript frameworks or build tools required**

## Project Structure

```
.
├── main.py          # FastAPI app + embedded UI
├── run.sh           # Start script (foreground or --daemon)
├── stop.sh          # Stop the daemonized server
├── requirements.txt
├── .gitignore
├── LICENSE
└── README.md
```

## Contributing

Pull requests are welcome! For major changes, please open an issue first.

## License

MIT License — see [LICENSE](LICENSE) for details.

---

Built by **DK APPS**. Simple tools that just work.