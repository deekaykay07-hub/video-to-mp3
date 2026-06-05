#!/usr/bin/env python3
"""
Video → MP3 Extractor
FastAPI + FFmpeg web app. Upload a video, get a clean MP3 download.

Branding: DK APPS
Run: uvicorn main:app --host 0.0.0.0 --port 6789
"""

import os
import uuid
import subprocess
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict

from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse

# Config
APP_DIR = Path(__file__).parent.resolve()
UPLOAD_DIR = APP_DIR / "uploads"
AUDIO_DIR = APP_DIR / "audio"
MAX_FILE_SIZE = 200 * 1024 * 1024  # 200 MB
CLEANUP_AFTER_HOURS = 2

# Ensure dirs
UPLOAD_DIR.mkdir(exist_ok=True)
AUDIO_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Video → MP3 Extractor")

# In-memory job store: job_id -> {"mp3_path": str, "original_name": str, "created": datetime}
jobs: Dict[str, Dict] = {}


def cleanup_old_files():
    """Remove files older than CLEANUP_AFTER_HOURS and stale job entries."""
    cutoff = datetime.now() - timedelta(hours=CLEANUP_AFTER_HOURS)
    for d in (UPLOAD_DIR, AUDIO_DIR):
        for p in d.glob("*"):
            try:
                if p.is_file() and datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
                    p.unlink(missing_ok=True)
            except Exception:
                pass
    # Clean jobs
    stale = [jid for jid, meta in jobs.items() if meta.get("created", datetime.now()) < cutoff]
    for jid in stale:
        jobs.pop(jid, None)


def extract_audio_to_mp3(input_path: Path, output_path: Path) -> float:
    """
    Run ffmpeg to extract audio as MP3.
    Returns duration in seconds if possible, else 0.
    """
    # -vn: no video, -acodec libmp3lame, good quality VBR
    cmd = [
        "ffmpeg", "-y",
        "-i", str(input_path),
        "-vn",
        "-acodec", "libmp3lame",
        "-q:a", "2",  # ~190 kbps VBR
        "-hide_banner", "-loglevel", "error",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {result.stderr[:500]}")

    # Try to get duration via ffprobe for UI feedback
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(output_path)],
            capture_output=True, text=True, check=True
        )
        dur = float(probe.stdout.strip())
        return dur
    except Exception:
        return 0.0


@app.on_event("startup")
async def on_startup():
    cleanup_old_files()


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(content=INDEX_HTML, status_code=200)


@app.post("/extract")
async def extract_audio(file: UploadFile = File(...)):
    cleanup_old_files()

    if not file.filename:
        raise HTTPException(400, "No file provided")

    # Basic content type check (not foolproof)
    if file.content_type and not file.content_type.startswith(("video/", "application/octet-stream")):
        # Allow octet-stream for some browsers
        pass

    # Save upload with unique name
    job_id = str(uuid.uuid4())
    orig_name = file.filename
    safe_stem = Path(orig_name).stem[:80].replace(" ", "_")
    upload_path = UPLOAD_DIR / f"{job_id}_{safe_stem}{Path(orig_name).suffix or '.mp4'}"

    # Stream write with size limit
    size = 0
    with open(upload_path, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)  # 1MB
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE_SIZE:
                f.close()
                upload_path.unlink(missing_ok=True)
                raise HTTPException(413, f"File too large (max {MAX_FILE_SIZE // (1024*1024)} MB)")
            f.write(chunk)

    # Output MP3 path
    mp3_path = AUDIO_DIR / f"{job_id}_{safe_stem}.mp3"

    try:
        duration = extract_audio_to_mp3(upload_path, mp3_path)
    except Exception as e:
        upload_path.unlink(missing_ok=True)
        mp3_path.unlink(missing_ok=True)
        raise HTTPException(500, f"Audio extraction failed: {str(e)}")

    # Cleanup source video to save space
    upload_path.unlink(missing_ok=True)

    # Record job
    jobs[job_id] = {
        "mp3_path": str(mp3_path),
        "original_name": orig_name,
        "created": datetime.now(),
        "duration": round(duration, 1) if duration else None,
        "size": mp3_path.stat().st_size if mp3_path.exists() else 0,
    }

    # Nice suggested filename for client
    suggested_name = Path(orig_name).stem + ".mp3"

    return JSONResponse({
        "job_id": job_id,
        "original_name": orig_name,
        "mp3_filename": mp3_path.name,
        "suggested_filename": suggested_name,
        "duration_sec": duration or None,
        "download_url": f"/download/{job_id}",
    })


@app.head("/download/{job_id}")
@app.get("/download/{job_id}")
async def download_mp3(job_id: str, request: Request):
    meta = jobs.get(job_id)
    if not meta:
        # Try to find file anyway (in case of restart)
        candidates = list(AUDIO_DIR.glob(f"{job_id}_*.mp3"))
        if not candidates:
            raise HTTPException(404, "File not found or expired")
        mp3_path = candidates[0]
        filename = mp3_path.name
    else:
        mp3_path = Path(meta["mp3_path"])
        if not mp3_path.exists():
            jobs.pop(job_id, None)
            raise HTTPException(404, "File expired or removed")

    # Use original stem for nicer download name
    if meta and meta.get("original_name"):
        orig = meta["original_name"]
        download_name = Path(orig).stem + ".mp3"
    else:
        # Fallback: strip our internal uuid_ prefix from disk filename
        stem = mp3_path.stem
        parts = stem.split("_", 1)
        if len(parts) == 2 and len(parts[0]) >= 8:
            clean = parts[1]
        else:
            clean = stem
        download_name = (clean if clean.endswith(".mp3") else clean + ".mp3")

    # Delete after successful download (background)
    def _cleanup():
        try:
            if mp3_path.exists():
                mp3_path.unlink()
            jobs.pop(job_id, None)
        except Exception:
            pass

    # Only cleanup on normal response if we want one-time download
    # For simplicity, keep file for a bit and let periodic cleanup handle it.
    # Uncomment next line if you want delete-on-download:
    # task = BackgroundTask(_cleanup) if meta else None

    headers = {
        "Content-Disposition": f'attachment; filename="{download_name}"',
    }
    return FileResponse(
        path=str(mp3_path),
        media_type="audio/mpeg",
        filename=download_name,
        headers=headers,
        # background=task,
    )


@app.get("/status/{job_id}")
async def job_status(job_id: str):
    meta = jobs.get(job_id)
    if not meta:
        return JSONResponse({"exists": False}, 404)
    return {
        "exists": True,
        "original_name": meta["original_name"],
        "duration_sec": meta.get("duration"),
        "size_bytes": meta.get("size"),
    }


# Embedded beautiful single-file UI (Tailwind via CDN + vanilla JS)
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Video → MP3 • Extractor</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
  <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&amp;family=Space+Grotesk:wght@500;600&amp;display=swap');
    
    :root {
      --primary: #6366f1;
    }
    
    body {
      font-family: 'Inter', system_ui, sans-serif;
    }
    
    .font-display {
      font-family: 'Space Grotesk', 'Inter', sans-serif;
      font-weight: 600;
    }

    .dropzone {
      transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
    }
    
    .dropzone.dragover {
      background-color: #f8fafc;
      border-color: #6366f1;
      transform: scale(1.01);
    }

    .section-header {
      letter-spacing: -0.025em;
    }

    .mp3-btn {
      transition: all 0.1s ease;
      box-shadow: 0 10px 15px -3px rgb(99 102 241 / 0.2), 0 4px 6px -4px rgb(99 102 241 / 0.2);
    }
    
    .mp3-btn:hover {
      transform: translateY(-2px);
      box-shadow: 0 20px 25px -5px rgb(99 102 241 / 0.25), 0 8px 10px -6px rgb(99 102 241 / 0.25);
    }

    .mp3-btn:active {
      transform: translateY(0);
    }

    .video-icon {
      animation: float 3s ease-in-out infinite;
    }

    .result-card {
      animation: popIn 0.4s cubic-bezier(0.34, 1.56, 0.64, 1);
    }

    .processing-bar {
      animation: progress 1.5s ease-in-out infinite;
    }

    @keyframes popIn {
      0% {
        opacity: 0;
        transform: scale(0.8) translateY(20px);
      }
      100% {
        opacity: 1;
        transform: scale(1) translateY(0);
      }
    }

    .file-info {
      font-size: 0.875rem;
      color: #64748b;
    }

    .stat {
      background: #f8fafc;
      border-radius: 9999px;
      padding: 2px 10px;
      font-size: 0.75rem;
      font-weight: 500;
    }
  </style>
</head>
<body class="bg-slate-950 text-slate-200">
  <div class="max-w-2xl mx-auto px-4 py-12">
    <!-- Top-left branding -->
    <div class="mb-4">
      <span class="text-[10px] font-semibold tracking-[3.5px] text-slate-400">DK APPS</span>
    </div>

    <!-- Header -->
    <div class="flex items-center gap-x-3 mb-10">
      <div class="w-11 h-11 bg-indigo-600 rounded-2xl flex items-center justify-center shadow-inner">
        <i class="fa-solid fa-headset text-white text-3xl"></i>
      </div>
      <div>
        <h1 class="font-display text-4xl tracking-tighter font-semibold">Video → MP3</h1>
        <p class="text-slate-400 text-sm -mt-0.5">Extract audio. Download instantly.</p>
      </div>
    </div>

    <!-- Main Card -->
    <div class="bg-slate-900 border border-slate-800 rounded-3xl shadow-2xl overflow-hidden">
      
      <!-- Upload Section -->
      <div id="upload-section" class="p-8">
        <div 
          id="dropzone"
          class="dropzone border-2 border-dashed border-slate-700 hover:border-slate-500 rounded-2xl p-10 text-center cursor-pointer bg-slate-950/50"
        >
          <div class="mx-auto w-16 h-16 bg-slate-800 rounded-2xl flex items-center justify-center mb-5">
            <i class="fa-solid fa-video text-4xl text-indigo-400 video-icon"></i>
          </div>
          
          <h3 class="font-semibold text-xl mb-1">Drop your video here</h3>
          <p class="text-slate-400 mb-5">or click to browse</p>
          
          <div class="inline-flex items-center gap-x-2 text-xs uppercase tracking-widest font-medium bg-slate-800 text-slate-400 px-3 py-1 rounded-full">
            <span>MP4 • MOV • AVI • MKV • WEBM</span>
          </div>
          
          <input type="file" id="file-input" class="hidden" accept="video/*,.mp4,.mov,.avi,.mkv,.webm,.m4v,.wmv">
        </div>

        <div class="mt-4 text-center">
          <div class="flex items-center justify-center gap-x-2 text-[10px] text-slate-500">
            <i class="fa-solid fa-shield-halved"></i>
            <span>Files are deleted after 2 hours</span>
          </div>
        </div>
      </div>

      <!-- Processing Section (hidden by default) -->
      <div id="processing-section" class="hidden p-8 bg-slate-950/70 border-t border-slate-800">
        <div class="flex items-start gap-4">
          <div class="w-10 h-10 bg-amber-500/10 text-amber-400 rounded-2xl flex-shrink-0 flex items-center justify-center">
            <i class="fa-solid fa-spinner fa-spin text-xl"></i>
          </div>
          <div class="flex-1 pt-0.5">
            <div class="flex items-baseline justify-between mb-2">
              <div>
                <div class="font-semibold" id="processing-filename">processing-video.mp4</div>
                <div class="text-xs text-slate-400" id="processing-size"></div>
              </div>
              <div class="stat text-amber-400">
                <i class="fa-solid fa-cog fa-spin mr-1"></i>
                <span>EXTRACTING</span>
              </div>
            </div>
            
            <div class="h-2 bg-slate-800 rounded-full overflow-hidden">
              <div class="h-2 bg-gradient-to-r from-amber-400 to-yellow-400 w-3/4 processing-bar rounded-full" style="width: 100%"></div>
            </div>
            <div class="mt-2 text-xs text-slate-400 flex items-center gap-x-1.5">
              <span>Using FFmpeg to separate audio track</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Success / Download Section -->
      <div id="result-section" class="hidden p-8 border-t border-slate-800 bg-slate-900">
        <div class="result-card">
          <div class="flex items-center gap-x-3 mb-5">
            <div class="w-9 h-9 bg-emerald-500/10 text-emerald-400 rounded-2xl flex items-center justify-center">
              <i class="fa-solid fa-check text-xl"></i>
            </div>
            <div>
              <div class="font-semibold text-lg tracking-tight">Audio extracted successfully</div>
              <div class="text-emerald-400 text-xs font-medium">READY TO DOWNLOAD</div>
            </div>
          </div>

          <div class="bg-slate-950 border border-slate-800 rounded-2xl p-4 mb-5">
            <div class="flex items-center justify-between">
              <div class="min-w-0">
                <div class="flex items-center gap-x-2 text-sm">
                  <i class="fa-solid fa-file-audio text-emerald-400"></i>
                  <span id="result-filename" class="font-medium text-slate-100 truncate"></span>
                </div>
                <div id="result-meta" class="text-xs text-slate-400 mt-0.5"></div>
              </div>
              <div class="text-right">
                <div class="inline-flex items-center rounded bg-emerald-900/30 text-emerald-400 text-[10px] px-2 py-px font-mono font-semibold">MP3</div>
              </div>
            </div>
          </div>

          <!-- The all-important Download Button -->
          <a 
            id="download-btn"
            href="#"
            class="mp3-btn w-full flex items-center justify-center gap-x-3 bg-indigo-600 hover:bg-indigo-500 active:bg-indigo-700 text-white font-semibold text-base py-4 px-8 rounded-2xl no-underline"
          >
            <i class="fa-solid fa-download text-lg"></i>
            <span>DOWNLOAD MP3</span>
          </a>

          <div class="flex items-center justify-center gap-3 mt-4">
            <button 
              onclick="resetUI()"
              class="text-sm flex items-center gap-x-1.5 px-3 py-1.5 text-slate-400 hover:text-slate-200 transition-colors"
            >
              <i class="fa-solid fa-redo text-xs"></i>
              <span class="font-medium text-xs">Process another video</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Error Section -->
      <div id="error-section" class="hidden p-8 border-t border-slate-800 bg-red-950/30">
        <div class="flex gap-x-3">
          <i class="fa-solid fa-exclamation-triangle text-red-400 mt-1"></i>
          <div class="flex-1">
            <div class="font-semibold text-red-300">Something went wrong</div>
            <div id="error-message" class="text-sm text-red-300/90 mt-0.5"></div>
            <button onclick="resetUI()" 
                    class="mt-4 text-xs font-medium px-4 py-1.5 bg-red-900/30 hover:bg-red-900/50 text-red-200 rounded-xl">
              Try again
            </button>
          </div>
        </div>
      </div>

    </div>

    <!-- Footer info -->
    <div class="mt-8 text-center">
      <div class="flex justify-center items-center gap-x-5 text-xs text-slate-500">
        <div class="flex items-center gap-x-1">
          <i class="fa-solid fa-microchip"></i>
          <span>Powered by FFmpeg</span>
        </div>
        <div>•</div>
        <div>Max 200 MB</div>
      </div>
    </div>
  </div>

  <script>
    const dropzone = document.getElementById('dropzone');
    const fileInput = document.getElementById('file-input');
    const uploadSection = document.getElementById('upload-section');
    const processingSection = document.getElementById('processing-section');
    const resultSection = document.getElementById('result-section');
    const errorSection = document.getElementById('error-section');

    let currentJobId = null;

    // Tailwind script run
    function initTailwind() {
      // Already using CDN classes
    }

    // Drag and drop
    dropzone.addEventListener('click', () => fileInput.click());

    dropzone.addEventListener('dragover', (e) => {
      e.preventDefault();
      dropzone.classList.add('dragover');
    });

    dropzone.addEventListener('dragleave', () => {
      dropzone.classList.remove('dragover');
    });

    dropzone.addEventListener('drop', (e) => {
      e.preventDefault();
      dropzone.classList.remove('dragover');
      if (e.dataTransfer.files.length > 0) {
        handleFile(e.dataTransfer.files[0]);
      }
    });

    fileInput.addEventListener('change', () => {
      if (fileInput.files.length > 0) {
        handleFile(fileInput.files[0]);
      }
    });

    function formatBytes(bytes) {
      if (!bytes) return '0 B';
      const k = 1024;
      const sizes = ['B', 'KB', 'MB', 'GB'];
      const i = Math.floor(Math.log(bytes) / Math.log(k));
      return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
    }

    function formatDuration(sec) {
      if (!sec) return '';
      const m = Math.floor(sec / 60);
      const s = Math.floor(sec % 60);
      return `${m}:${s.toString().padStart(2, '0')}`;
    }

    async function handleFile(file) {
      // Validate roughly
      if (!file.type.startsWith('video/') && !file.name.match(/\.(mp4|mov|avi|mkv|webm|m4v|wmv)$/i)) {
        showError("Please select a valid video file.");
        return;
      }

      // Show processing state immediately
      showProcessing(file);

      const formData = new FormData();
      formData.append('file', file);

      try {
        const resp = await fetch('/extract', {
          method: 'POST',
          body: formData,
        });

        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}));
          throw new Error(err.detail || `Server error (${resp.status})`);
        }

        const data = await resp.json();
        currentJobId = data.job_id;

        showResult(data);
      } catch (err) {
        console.error(err);
        showError(err.message || "Upload or processing failed. Try a different file.");
      }
    }

    function showProcessing(file) {
      uploadSection.classList.add('hidden');
      processingSection.classList.remove('hidden');
      resultSection.classList.add('hidden');
      errorSection.classList.add('hidden');

      document.getElementById('processing-filename').textContent = file.name;
      document.getElementById('processing-size').textContent = formatBytes(file.size);
    }

    function showResult(data) {
      processingSection.classList.add('hidden');
      resultSection.classList.remove('hidden');
      uploadSection.classList.add('hidden');
      errorSection.classList.add('hidden');

      const nameEl = document.getElementById('result-filename');
      const metaEl = document.getElementById('result-meta');
      const dlBtn = document.getElementById('download-btn');

      const displayName = data.suggested_filename || data.mp3_filename || (data.original_name ? data.original_name.replace(/\.[^/.]+$/, "") + ".mp3" : "audio.mp3");
      nameEl.textContent = displayName;

      let meta = '';
      if (data.original_name) meta += data.original_name;
      if (data.duration_sec) {
        meta += meta ? ' • ' : '';
        meta += formatDuration(data.duration_sec);
      }
      metaEl.textContent = meta || 'High quality MP3';

      // The key download button action
      dlBtn.href = data.download_url;
      dlBtn.onclick = (e) => {
        // Let the browser handle the download naturally via the anchor + headers
        // Optional: give visual feedback
        const origText = dlBtn.innerHTML;
        dlBtn.innerHTML = `<i class="fa-solid fa-check mr-2"></i> DOWNLOADING...`;
        setTimeout(() => {
          if (dlBtn) dlBtn.innerHTML = origText;
        }, 2200);
      };

      // Also allow direct keyboard access etc. Use nice name for "Save as"
      dlBtn.setAttribute('download', displayName);
    }

    function showError(message) {
      processingSection.classList.add('hidden');
      resultSection.classList.add('hidden');
      uploadSection.classList.add('hidden');
      errorSection.classList.remove('hidden');

      document.getElementById('error-message').textContent = message;
    }

    window.resetUI = function() {
      // Full reset
      uploadSection.classList.remove('hidden');
      processingSection.classList.add('hidden');
      resultSection.classList.add('hidden');
      errorSection.classList.add('hidden');

      fileInput.value = '';
      currentJobId = null;

      // Clean any previous download hrefs
      const dl = document.getElementById('download-btn');
      if (dl) dl.href = '#';
    }

    // Keyboard support: press / to focus upload or something, but simple is fine
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && document.activeElement.tagName === 'BODY') {
        e.preventDefault();
        fileInput.click();
      }
    });

    // Boot
    initTailwind();
    console.log('%c[Video→MP3] UI ready. Drop a video!', 'color:#64748b');
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    import uvicorn
    print("Starting Video→MP3 extractor on http://0.0.0.0:6789")
    uvicorn.run("main:app", host="0.0.0.0", port=6789, reload=False)
