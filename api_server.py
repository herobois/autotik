#!/usr/bin/env python3
"""
TikTok Automation API Server
FastAPI backend for Render deployment
"""

import os
import re
import asyncio
import tempfile
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Security, Depends
from fastapi.security import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import uvicorn
import uuid
from datetime import datetime

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

# API Key Configuration
API_KEY = os.getenv("API_KEY", "your-secret-key-here")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

async def verify_api_key(api_key: str = Security(api_key_header)):
    """Verify API key from request header"""
    if api_key is None:
        raise HTTPException(
            status_code=401,
            detail="Missing API Key. Include 'X-API-Key' header."
        )
    if api_key != API_KEY:
        raise HTTPException(
            status_code=403,
            detail="Invalid API Key"
        )
    return api_key

app = FastAPI(
    title="TikTok Automation API",
    description="Download TikTok videos, upload to R2, and repost",
    version="1.0.0"
)

# CORS for Next.js frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Update with your Next.js domain in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ══════════════════════════════════════════════════════════════════════════════
# URL Detection
# ══════════════════════════════════════════════════════════════════════════════

def detect_url_type(url: str) -> str:
    """
    Detect if URL is a single video or a profile.
    Returns: 'video' or 'profile'
    """
    # Video URL: https://www.tiktok.com/@username/video/1234567890
    if re.search(r'/video/\d+', url):
        return 'video'
    
    # Profile URL: https://www.tiktok.com/@username
    if re.search(r'tiktok\.com/@[\w.]+/?$', url):
        return 'profile'
    
    # Default to profile if uncertain
    return 'profile'

# ══════════════════════════════════════════════════════════════════════════════
# Models
# ══════════════════════════════════════════════════════════════════════════════

class ProcessRequest(BaseModel):
    url: str  # Can be video URL or profile URL
    batch_size: int = 50  # For profile URLs: process videos in batches

class DownloadRequest(BaseModel):
    video_url: str

class ProfileRequest(BaseModel):
    profile_url: str
    max_videos: int = 10

class JobStatus(BaseModel):
    job_id: str
    status: str  # pending, processing, completed, failed
    message: str
    progress: Optional[dict] = None

# Simple in-memory job queue (use Redis in production)
jobs = {}
job_logs = {}  # Store progress logs for SSE streaming

# ══════════════════════════════════════════════════════════════════════════════
# Routes
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/")
async def root():
    return {
        "service": "TikTok Automation API",
        "status": "running",
        "authentication": "API Key required (X-API-Key header)",
        "endpoints": {
            "/process": "Smart processing (auto-detects video or profile URL)",
            "/download": "Download single video",
            "/profile/automate": "Automate profile videos",
            "/jobs/{job_id}": "Check job status",
            "/jobs/{job_id}/stream": "Stream job progress (SSE)",
        }
    }

@app.get("/health")
async def health_check():
    """Health check for Render (no auth required)"""
    return {"status": "healthy"}

@app.post("/process")
async def process_url(request: ProcessRequest, background_tasks: BackgroundTasks, api_key: str = Depends(verify_api_key)):
    """
    Smart processing: Auto-detect video or profile URL
    - Video URL: Download → Upload to R2 → Post → Delete
    - Profile URL: Batch process 50 videos at a time
    """
    url = request.url.strip()
    url_type = detect_url_type(url)
    
    job_id = str(uuid.uuid4())
    job_logs[job_id] = []
    
    if url_type == 'video':
        # Single video processing
        jobs[job_id] = {
            "status": "pending",
            "message": "Processing single video",
            "url": url,
            "type": "video",
            "progress": {"current": 0, "total": 1},
            "created_at": datetime.utcnow().isoformat(),
        }
        background_tasks.add_task(process_single_video, job_id, url)
    else:
        # Profile processing with batching
        jobs[job_id] = {
            "status": "pending",
            "message": "Processing profile videos in batches",
            "url": url,
            "type": "profile",
            "batch_size": request.batch_size,
            "progress": {"current": 0, "total": 0, "batch": 0},
            "created_at": datetime.utcnow().isoformat(),
        }
        background_tasks.add_task(process_profile_batched, job_id, url, request.batch_size)
    
    return {
        "job_id": job_id,
        "url_type": url_type,
        "status": "pending",
        "message": f"{'Single video' if url_type == 'video' else 'Profile batch'} processing started",
    }

@app.post("/download")
async def download_video(request: DownloadRequest, api_key: str = Depends(verify_api_key)):
    """
    Download a single TikTok video (no watermark)
    Returns video metadata and R2 URL
    """
    try:
        # Import here to avoid import errors if modules aren't available
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        
        from tiktok_downloader import run, extract_video_id, pick_best_url, download_file, COOKIES
        
        video_url = request.video_url
        video_id = extract_video_id(video_url)
        
        # Extract video data
        item = await run(video_url, video_id, headless=True)
        if not item:
            raise HTTPException(status_code=400, detail="Failed to extract video data")
        
        caption = item.get("desc", "")
        author = item.get("author", {}).get("unique_id", "unknown")
        video = item.get("video", {})
        
        dl_url, label = pick_best_url(video)
        if not dl_url:
            raise HTTPException(status_code=400, detail="No download URL found")
        
        # Download to temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            tmp_path = Path(tf.name)
        
        ok = download_file(dl_url, tmp_path, referer=video_url, cookies=COOKIES)
        if not ok:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="Download failed")
        
        # Upload to R2
        from tiktok_profile_automation import upload_to_r2
        r2_key = f"videos/{video_id}.mp4"
        upload_to_r2(tmp_path, r2_key)
        
        # Clean up
        tmp_path.unlink(missing_ok=True)
        
        return {
            "success": True,
            "video_id": video_id,
            "author": author,
            "caption": caption,
            "r2_key": r2_key,
            "quality": label,
        }
    
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Import error: {str(e)}")
    except Exception as e:
        import traceback
        error_detail = f"{str(e)}\n\nTraceback:\n{traceback.format_exc()}"
        raise HTTPException(status_code=500, detail=error_detail)

@app.post("/profile/automate")
async def automate_profile(request: ProfileRequest, background_tasks: BackgroundTasks, api_key: str = Depends(verify_api_key)):
    """
    Start profile automation in background
    Returns job_id to track progress
    """
    import uuid
    
    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "status": "pending",
        "message": "Job queued",
        "profile_url": request.profile_url,
        "max_videos": request.max_videos,
        "progress": {"current": 0, "total": 0},
    }
    
    # Run in background
    background_tasks.add_task(run_profile_automation, job_id, request.profile_url, request.max_videos)
    
    return {
        "job_id": job_id,
        "status": "pending",
        "message": "Profile automation started",
    }

@app.get("/jobs/{job_id}")
async def get_job_status(job_id: str, api_key: str = Depends(verify_api_key)):
    """Get job status and progress"""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return jobs[job_id]

@app.get("/jobs/{job_id}/stream")
async def stream_job_progress(job_id: str, api_key: str = Depends(verify_api_key)):
    """
    Stream job progress using Server-Sent Events (SSE)
    Real-time updates as the job processes
    """
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    
    async def event_generator():
        last_index = 0
        while True:
            # Send new log entries
            if job_id in job_logs:
                logs = job_logs[job_id][last_index:]
                for log in logs:
                    yield f"data: {log}\n\n"
                last_index = len(job_logs[job_id])
            
            # Send current status
            if job_id in jobs:
                job = jobs[job_id]
                yield f"data: {{'status': '{job['status']}', 'progress': {job['progress']}}}\n\n"
                
                # Stop if job completed or failed
                if job['status'] in ['completed', 'failed']:
                    break
            
            await asyncio.sleep(0.5)
    
    return StreamingResponse(event_generator(), media_type="text/event-stream")

# ══════════════════════════════════════════════════════════════════════════════
# Background Tasks
# ══════════════════════════════════════════════════════════════════════════════

def log_progress(job_id: str, message: str):
    """Add log message to job"""
    if job_id in job_logs:
        job_logs[job_id].append(message)
        print(f"[{job_id}] {message}")

async def process_single_video(job_id: str, video_url: str):
    """
    Process single video: Download → R2 Upload → TikTok Post → R2 Delete
    """
    try:
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        
        from tiktok_downloader import run, extract_video_id, pick_best_url, download_file, COOKIES
        from tiktok_profile_automation import upload_to_r2, download_from_r2, upload_to_tiktok, delete_from_r2
        
        jobs[job_id]["status"] = "processing"
        log_progress(job_id, f"🎬 Starting single video processing")
        log_progress(job_id, f"🔗 URL: {video_url}")
        
        # Extract video ID
        video_id = extract_video_id(video_url)
        log_progress(job_id, f"🆔 Video ID: {video_id}")
        
        # Extract video data
        log_progress(job_id, f"📡 Extracting video data...")
        item = await run(video_url, video_id, headless=True)
        if not item:
            raise Exception("Failed to extract video data")
        
        caption = item.get("desc", "")
        author = item.get("author", {}).get("unique_id", "unknown")
        video = item.get("video", {})
        
        log_progress(job_id, f"👤 Author: @{author}")
        log_progress(job_id, f"💬 Caption: {caption[:50]}...")
        
        # Get download URL
        dl_url, label = pick_best_url(video)
        if not dl_url:
            raise Exception("No download URL found")
        
        log_progress(job_id, f"📥 Downloading video [{label}]...")
        
        # Download to temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            tmp_path = Path(tf.name)
        
        ok = download_file(dl_url, tmp_path, referer=video_url, cookies=COOKIES)
        if not ok:
            tmp_path.unlink(missing_ok=True)
            raise Exception("Download failed")
        
        file_size = tmp_path.stat().st_size / 1_048_576
        log_progress(job_id, f"✅ Downloaded: {file_size:.1f} MB")
        
        # Upload to R2
        log_progress(job_id, f"☁️ Uploading to Cloudflare R2...")
        r2_key = f"videos/{video_id}.mp4"
        
        try:
            upload_to_r2(tmp_path, r2_key)
            log_progress(job_id, f"✅ Uploaded to R2: {r2_key}")
        except Exception as e:
            tmp_path.unlink(missing_ok=True)
            raise Exception(f"R2 upload failed: {str(e)}")
        
        # Clean up download temp
        tmp_path.unlink(missing_ok=True)
        
        # Download from R2 and upload to TikTok
        log_progress(job_id, f"📤 Posting to your TikTok...")
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            r2_download_path = Path(tf.name)
        
        try:
            download_from_r2(r2_key, r2_download_path)
            success = await upload_to_tiktok(r2_download_path, caption)
            r2_download_path.unlink(missing_ok=True)
            
            if success:
                log_progress(job_id, f"✅ Posted to TikTok")
            else:
                raise Exception("TikTok upload failed")
        except Exception as e:
            r2_download_path.unlink(missing_ok=True)
            raise Exception(f"TikTok upload failed: {str(e)}")
        
        # Delete from R2
        log_progress(job_id, f"🗑️ Deleting from R2...")
        delete_from_r2(r2_key)
        log_progress(job_id, f"✅ Deleted from R2")
        
        jobs[job_id]["status"] = "completed"
        jobs[job_id]["progress"]["current"] = 1
        jobs[job_id]["message"] = "Video processed successfully"
        log_progress(job_id, f"🎉 Single video processing completed!")
        
    except Exception as e:
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["message"] = str(e)
        log_progress(job_id, f"❌ Error: {str(e)}")

async def process_profile_batched(job_id: str, profile_url: str, batch_size: int = 50):
    """
    Process profile videos in batches:
    - Load 50 videos
    - Process each: Download → R2 → TikTok → Delete from R2
    - Load next 50 videos
    - Repeat until all done
    """
    try:
        from tiktok_profile_automation import extract_profile_videos, download_video, upload_to_r2, download_from_r2, upload_to_tiktok, delete_from_r2
        
        jobs[job_id]["status"] = "processing"
        log_progress(job_id, f"🎬 Starting profile batch processing")
        log_progress(job_id, f"🔗 Profile: {profile_url}")
        log_progress(job_id, f"📦 Batch size: {batch_size}")
        
        # Extract all videos from profile
        log_progress(job_id, f"📡 Extracting videos from profile...")
        all_videos = await extract_profile_videos(profile_url, max_videos=1000)  # Get all
        
        if not all_videos:
            raise Exception("No videos found in profile")
        
        total_videos = len(all_videos)
        jobs[job_id]["progress"]["total"] = total_videos
        log_progress(job_id, f"✅ Found {total_videos} videos")
        
        # Process in batches
        batch_num = 0
        for i in range(0, total_videos, batch_size):
            batch = all_videos[i:i + batch_size]
            batch_num += 1
            jobs[job_id]["progress"]["batch"] = batch_num
            
            log_progress(job_id, f"\n📦 Batch {batch_num}: Processing {len(batch)} videos")
            
            # Process each video in batch
            for idx, video_data in enumerate(batch, 1):
                video_idx = i + idx
                jobs[job_id]["progress"]["current"] = video_idx
                
                video_url = video_data["video_url"]
                video_id = video_data["video_id"]
                caption = video_data["caption"]
                
                log_progress(job_id, f"\n🎥 Video {video_idx}/{total_videos} (@{video_data['author']})")
                log_progress(job_id, f"🔗 {video_url}")
                
                # Download
                log_progress(job_id, f"📥 Downloading...")
                tmp_path, extracted_caption = await download_video(video_url, video_id)
                if not tmp_path:
                    log_progress(job_id, f"⚠️ Skipping (download failed)")
                    continue
                
                caption = extracted_caption or caption
                file_size = tmp_path.stat().st_size / 1_048_576
                log_progress(job_id, f"✅ Downloaded: {file_size:.1f} MB")
                
                # Upload to R2
                log_progress(job_id, f"☁️ Uploading to R2...")
                r2_key = f"videos/{video_id}.mp4"
                try:
                    upload_to_r2(tmp_path, r2_key)
                    log_progress(job_id, f"✅ Uploaded to R2")
                except Exception as e:
                    log_progress(job_id, f"❌ R2 upload failed: {e}")
                    tmp_path.unlink(missing_ok=True)
                    continue
                
                tmp_path.unlink(missing_ok=True)
                
                # Download from R2 and post to TikTok
                log_progress(job_id, f"📤 Posting to TikTok...")
                with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
                    r2_download_path = Path(tf.name)
                
                try:
                    download_from_r2(r2_key, r2_download_path)
                    success = await upload_to_tiktok(r2_download_path, caption)
                    r2_download_path.unlink(missing_ok=True)
                    
                    if success:
                        log_progress(job_id, f"✅ Posted to TikTok")
                        # Delete from R2
                        log_progress(job_id, f"🗑️ Deleting from R2...")
                        delete_from_r2(r2_key)
                        log_progress(job_id, f"✅ Deleted from R2")
                    else:
                        log_progress(job_id, f"⚠️ TikTok upload failed, keeping in R2")
                except Exception as e:
                    log_progress(job_id, f"❌ Error: {e}")
                    r2_download_path.unlink(missing_ok=True)
            
            log_progress(job_id, f"✅ Batch {batch_num} completed ({len(batch)} videos)")
        
        jobs[job_id]["status"] = "completed"
        jobs[job_id]["message"] = f"Processed {total_videos} videos in {batch_num} batches"
        log_progress(job_id, f"🎉 All batches completed! Total: {total_videos} videos")
        
    except Exception as e:
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["message"] = str(e)
        log_progress(job_id, f"❌ Error: {str(e)}")

# ══════════════════════════════════════════════════════════════════════════════
# Server
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
