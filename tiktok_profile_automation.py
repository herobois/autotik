#!/usr/bin/env python3
"""
TikTok Profile Automation
=========================
Full workflow:
1. Extract all video URLs from a TikTok profile
2. Download each video (no watermark) with original caption
3. Upload to Cloudflare R2
4. Post to your TikTok with same caption
5. Delete from R2 after successful upload

Usage:
    .venv/bin/python tiktok_profile_automation.py @username
    .venv/bin/python tiktok_profile_automation.py https://www.tiktok.com/@username

Environment Variables Required:
    - CLOUDFLARE_ACCOUNT_ID
    - CLOUDFLARE_R2_ACCESS_KEY_ID
    - CLOUDFLARE_R2_SECRET_ACCESS_KEY
    - CLOUDFLARE_R2_BUCKET_NAME
"""

import os
import sys
import re
import json
import asyncio
import tempfile
from pathlib import Path
from playwright.async_api import async_playwright
import boto3
from botocore.client import Config

# Load cookies
COOKIES_FILE = Path(__file__).parent / "cookies.json"
COOKIES = json.loads(COOKIES_FILE.read_text()) if COOKIES_FILE.exists() else []


# ══════════════════════════════════════════════════════════════════════════════
# Cloudflare R2 Setup
# ══════════════════════════════════════════════════════════════════════════════

def get_r2_client():
    """Initialize boto3 client for Cloudflare R2."""
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    access_key = os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")
    
    if not all([account_id, access_key, secret_key]):
        raise ValueError(
            "Missing R2 credentials. Set:\n"
            "  CLOUDFLARE_ACCOUNT_ID\n"
            "  CLOUDFLARE_R2_ACCESS_KEY_ID\n"
            "  CLOUDFLARE_R2_SECRET_ACCESS_KEY"
        )
    
    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(signature_version="s3v4"),
    )


def upload_to_r2(file_path: Path, object_key: str) -> str:
    """Upload file to R2, return object key."""
    bucket = os.getenv("CLOUDFLARE_R2_BUCKET_NAME", "tiktok-videos")
    r2 = get_r2_client()
    
    try:
        with open(file_path, "rb") as f:
            r2.upload_fileobj(f, bucket, object_key)
        
        print(f"  ✓ Uploaded to R2: {object_key}")
        return object_key
    except Exception as e:
        error_msg = str(e)
        if "AccessDenied" in error_msg:
            raise Exception(
                "R2 Access Denied. Check:\n"
                "1. Cloudflare R2 token has 'Object Read & Write' permissions\n"
                "2. Environment variables are set correctly in Render:\n"
                f"   - CLOUDFLARE_ACCOUNT_ID\n"
                f"   - CLOUDFLARE_R2_ACCESS_KEY_ID\n"
                f"   - CLOUDFLARE_R2_SECRET_ACCESS_KEY\n"
                f"   - CLOUDFLARE_R2_BUCKET_NAME = {bucket}\n"
                f"Original error: {error_msg}"
            )
        raise


def download_from_r2(object_key: str, dest_path: Path):
    """Download file from R2."""
    bucket = os.getenv("CLOUDFLARE_R2_BUCKET_NAME", "tiktok-videos")
    r2 = get_r2_client()
    
    with open(dest_path, "wb") as f:
        r2.download_fileobj(bucket, object_key, f)
    
    print(f"  ✓ Downloaded from R2: {object_key}")


def delete_from_r2(object_key: str):
    """Delete file from R2."""
    bucket = os.getenv("CLOUDFLARE_R2_BUCKET_NAME", "tiktok-videos")
    r2 = get_r2_client()
    r2.delete_object(Bucket=bucket, Key=object_key)
    print(f"  ✓ Deleted from R2: {object_key}")


# ══════════════════════════════════════════════════════════════════════════════
# TikTok Profile Scraping
# ══════════════════════════════════════════════════════════════════════════════

async def extract_profile_videos(profile_url: str, max_videos: int = 50) -> list[dict]:
    """
    Extract all video URLs + metadata from a TikTok profile.
    Returns list of {video_url, caption, video_id, author}
    """
    print(f"\n[1/5] Extracting videos from profile...")
    
    videos = []
    
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        await ctx.add_cookies(COOKIES)
        page = await ctx.new_page()
        
        # Navigate to profile
        await page.goto(profile_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)
        
        # Scroll to load videos
        for _ in range(5):  # Scroll 5 times to load more videos
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(2000)
        
        # Extract video data from page
        html = await page.content()
        
        # Try to extract from __UNIVERSAL_DATA_FOR_REHYDRATION__
        m = re.search(
            r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>\s*(\{.+?\})\s*</script>',
            html,
            re.DOTALL,
        )
        
        if m:
            try:
                data = json.loads(m.group(1))
                default = data.get("__DEFAULT_SCOPE__", {})
                
                # Try webapp.user-detail path
                user_detail = default.get("webapp.user-detail", {})
                items = user_detail.get("itemList", [])
                
                for item in items[:max_videos]:
                    video_id = item.get("id", "")
                    if not video_id:
                        continue
                    
                    author = item.get("author", {}).get("uniqueId", "unknown")
                    caption = item.get("desc", "")
                    
                    videos.append({
                        "video_url": f"https://www.tiktok.com/@{author}/video/{video_id}",
                        "video_id": video_id,
                        "author": author,
                        "caption": caption,
                    })
                
                print(f"  ✓ Found {len(videos)} videos")
            except Exception as e:
                print(f"  ⚠ Error parsing profile data: {e}")
        
        await browser.close()
    
    return videos


# ══════════════════════════════════════════════════════════════════════════════
# Download Video (using existing tiktok_downloader.py logic)
# ══════════════════════════════════════════════════════════════════════════════

async def download_video(video_url: str, video_id: str) -> tuple[Path | None, str]:
    """
    Download video to temp file, return (path, caption).
    Uses same extraction logic as tiktok_downloader.py.
    """
    import sys
    import tempfile
    from tiktok_downloader import run, pick_best_url, download_file
    
    print(f"\n  → Downloading video {video_id}...")
    
    # Extract video data using existing downloader
    item = await run(video_url, video_id, headless=True)
    if not item:
        print(f"  ✗ Failed to extract video data")
        return None, ""
    
    caption = item.get("desc", "")
    video = item.get("video", {})
    
    dl_url, label = pick_best_url(video)
    if not dl_url:
        print(f"  ✗ No download URL found")
        return None, caption
    
    # Download to temp file
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tmp_path = Path(tf.name)
    
    print(f"  → Downloading [{label}]...")
    ok = download_file(dl_url, tmp_path, referer=video_url, cookies=COOKIES)
    
    if ok:
        print(f"  ✓ Downloaded: {tmp_path.stat().st_size / 1_048_576:.1f} MB")
        return tmp_path, caption
    
    # Try fallbacks
    for key in ("play_addr_h264", "play_addr_265", "play_addr"):
        urls = video.get(key, {}).get("url_list", [])
        if urls and urls[0] and urls[0] != dl_url:
            print(f"  → Trying fallback [{key}]...")
            ok = download_file(urls[0], tmp_path, referer=video_url, cookies=COOKIES)
            if ok:
                print(f"  ✓ Downloaded: {tmp_path.stat().st_size / 1_048_576:.1f} MB")
                return tmp_path, caption
    
    tmp_path.unlink(missing_ok=True)
    return None, caption


# ══════════════════════════════════════════════════════════════════════════════
# Upload to TikTok
# ══════════════════════════════════════════════════════════════════════════════

async def upload_to_tiktok(video_path: Path, caption: str) -> bool:
    """
    Upload video to TikTok using Playwright automation.
    Returns True if successful.
    """
    print(f"\n  → Uploading to TikTok...")
    
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=False)
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        await ctx.add_cookies(COOKIES)
        page = await ctx.new_page()
        
        # Navigate to upload page
        await page.goto("https://www.tiktok.com/creator-center/upload", timeout=30000)
        await page.wait_for_timeout(3000)
        
        # Upload file
        try:
            file_input = page.locator('input[type="file"]').first
            await file_input.set_input_files(str(video_path.resolve()))
            await page.wait_for_timeout(5000)
            
            # Set caption
            if caption:
                caption_field = page.locator(
                    'div[contenteditable="true"],'
                    'textarea[placeholder*="caption"]'
                ).first
                await caption_field.click()
                await caption_field.fill(caption)
                print(f"  ✓ Caption: {caption[:50]}...")
            
            # Click Post
            await page.wait_for_timeout(10000)  # Wait for processing
            post_button = page.locator('button:has-text("Post"), button:has-text("Publish")').first
            await post_button.click()
            await page.wait_for_timeout(5000)
            
            print(f"  ✓ Posted to TikTok")
            await browser.close()
            return True
            
        except Exception as e:
            print(f"  ✗ Upload failed: {e}")
            await browser.close()
            return False


# ══════════════════════════════════════════════════════════════════════════════
# Main Workflow
# ══════════════════════════════════════════════════════════════════════════════

async def process_profile(profile_url: str, max_videos: int = 10):
    """
    Complete automation workflow:
    Profile → Download → R2 → TikTok → Delete from R2
    """
    print("=" * 70)
    print("  TikTok Profile Automation")
    print("=" * 70)
    print(f"\nProfile: {profile_url}")
    print(f"Max videos: {max_videos}\n")
    
    # Step 1: Extract all video URLs from profile
    videos = await extract_profile_videos(profile_url, max_videos)
    
    if not videos:
        print("\n✗ No videos found in profile")
        return
    
    print(f"\n[2/5] Found {len(videos)} videos to process\n")
    
    # Step 2-5: Process each video
    for idx, video_data in enumerate(videos, 1):
        print(f"\n{'='*70}")
        print(f"Processing video {idx}/{len(videos)}: @{video_data['author']}")
        print(f"{'='*70}")
        
        video_url = video_data["video_url"]
        video_id = video_data["video_id"]
        original_caption = video_data["caption"]
        
        # Step 2: Download video
        print(f"\n[2/5] Downloading video...")
        tmp_path, extracted_caption = await download_video(video_url, video_id)
        
        if not tmp_path:
            print(f"  ✗ Skipping video {video_id}")
            continue
        
        caption = extracted_caption or original_caption
        
        # Step 3: Upload to R2
        print(f"\n[3/5] Uploading to Cloudflare R2...")
        r2_key = f"videos/{video_id}.mp4"
        try:
            upload_to_r2(tmp_path, r2_key)
        except Exception as e:
            print(f"  ✗ R2 upload failed: {e}")
            tmp_path.unlink(missing_ok=True)
            continue
        
        # Clean up temp download
        tmp_path.unlink(missing_ok=True)
        
        # Step 4: Download from R2 and upload to TikTok
        print(f"\n[4/5] Posting to your TikTok...")
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            r2_download_path = Path(tf.name)
        
        try:
            download_from_r2(r2_key, r2_download_path)
            success = await upload_to_tiktok(r2_download_path, caption)
        except Exception as e:
            print(f"  ✗ TikTok upload failed: {e}")
            success = False
        finally:
            r2_download_path.unlink(missing_ok=True)
        
        # Step 5: Delete from R2
        if success:
            print(f"\n[5/5] Cleaning up R2...")
            try:
                delete_from_r2(r2_key)
            except Exception as e:
                print(f"  ⚠ Failed to delete from R2: {e}")
        else:
            print(f"\n  ⚠ Keeping video in R2 (upload failed)")
        
        print(f"\n{'✓' if success else '✗'} Video {idx}/{len(videos)} {'completed' if success else 'failed'}")
    
    print(f"\n{'='*70}")
    print("  Automation complete!")
    print(f"{'='*70}\n")


def main():
    if len(sys.argv) < 2:
        print("Usage: tiktok_profile_automation.py @username [max_videos]")
        print("   or: tiktok_profile_automation.py https://www.tiktok.com/@username [max_videos]")
        sys.exit(1)
    
    profile_input = sys.argv[1].strip()
    max_videos = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    
    # Normalize profile URL
    if profile_input.startswith("@"):
        profile_url = f"https://www.tiktok.com/{profile_input}"
    elif "tiktok.com/@" in profile_input:
        profile_url = profile_input
    else:
        print(f"✗ Invalid input: {profile_input}")
        print("  Provide @username or full TikTok profile URL")
        sys.exit(1)
    
    asyncio.run(process_profile(profile_url, max_videos))


if __name__ == "__main__":
    main()
