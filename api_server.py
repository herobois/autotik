#!/usr/bin/env python3
"""
TikTok Automation API Server
FastAPI backend for Render deployment
"""

import os
import asyncio
import tempfile
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

# Load environment variables
from dotenv import load_dotenv
load_dotenv()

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
# Models
# ══════════════════════════════════════════════════════════════════════════════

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

# ══════════════════════════════════════════════════════════════════════════════
# Routes
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/")
async def root():
    return {
        "service": "TikTok Automation API",
        "status": "running",
        "endpoints": {
            "/download": "Download single video",
            "/profile/automate": "Automate profile videos",
            "/jobs/{job_id}": "Check job status",
        }
    }

@app.get("/health")
async def health_check():
    """Health check for Render"""
    return {"status": "healthy"}

@app.post("/download")
async def download_video(request: DownloadRequest):
    """
    Download a single TikTok video (no watermark)
    Returns video metadata and R2 URL
    """
    try:
        from tiktok_downloader import run, extract_video_id, pick_best_url, download_file, COOKIES
        import json
        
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
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/profile/automate")
async def automate_profile(request: ProfileRequest, background_tasks: BackgroundTasks):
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
async def get_job_status(job_id: str):
    """Get job status and progress"""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return jobs[job_id]

# ══════════════════════════════════════════════════════════════════════════════
# Background Tasks
# ══════════════════════════════════════════════════════════════════════════════

async def run_profile_automation(job_id: str, profile_url: str, max_videos: int):
    """Background task for profile automation"""
    try:
        from tiktok_profile_automation import extract_profile_videos, download_video, upload_to_r2, download_from_r2, upload_to_tiktok, delete_from_r2
        
        jobs[job_id]["status"] = "processing"
        jobs[job_id]["message"] = "Extracting videos from profile..."
        
        # Extract videos
        videos = await extract_profile_videos(profile_url, max_videos)
        jobs[job_id]["progress"]["total"] = len(videos)
        
        if not videos:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["message"] = "No videos found in profile"
            return
        
        # Process each video
        for idx, video_data in enumerate(videos, 1):
            jobs[job_id]["progress"]["current"] = idx
            jobs[job_id]["message"] = f"Processing video {idx}/{len(videos)}"
            
            video_url = video_data["video_url"]
            video_id = video_data["video_id"]
            caption = video_data["caption"]
            
            # Download
            tmp_path, extracted_caption = await download_video(video_url, video_id)
            if not tmp_path:
                continue
            
            caption = extracted_caption or caption
            
            # Upload to R2
            r2_key = f"videos/{video_id}.mp4"
            upload_to_r2(tmp_path, r2_key)
            tmp_path.unlink(missing_ok=True)
            
            # Download from R2 and upload to TikTok
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
                r2_download_path = Path(tf.name)
            
            download_from_r2(r2_key, r2_download_path)
            success = await upload_to_tiktok(r2_download_path, caption)
            r2_download_path.unlink(missing_ok=True)
            
            # Delete from R2
            if success:
                delete_from_r2(r2_key)
        
        jobs[job_id]["status"] = "completed"
        jobs[job_id]["message"] = f"Processed {len(videos)} videos"
    
    except Exception as e:
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["message"] = str(e)

# ══════════════════════════════════════════════════════════════════════════════
# Server
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
