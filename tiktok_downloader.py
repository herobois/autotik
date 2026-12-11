#!/usr/bin/env python3
"""
TikTok watermark-free video downloader — Playwright edition.

Extraction strategy (in order):
  1. Navigate to the main video page, intercept /api/item/detail/ JSON
  2. Extract __NEXT_DATA__ or SIGI_STATE JSON embedded in the page HTML
  3. Intercept any CDN video segment request as last resort

The /player/api/v1/items endpoint is intentionally NOT used — it has a
strict per-IP rate limit (error 42901) that fires even with valid cookies.

Usage:
    .venv/bin/python tiktok_downloader.py <url>
    .venv/bin/python tiktok_downloader.py
"""

import re
import sys
import json
import asyncio
import requests
from pathlib import Path
from playwright.async_api import async_playwright

# ─── Cookies ──────────────────────────────────────────────────────────────────
# Loaded from cookies.json if it exists, otherwise uses HARDCODED_COOKIES below.
_COOKIES_FILE = Path(__file__).parent / "cookies.json"

HARDCODED_COOKIES = [
  {"name": "msToken",                 "value": "HVDMmTPZ_w10zhEE8s6drtZ_Xggrax_-uDj_IjiSLO-v-BeoDGvLxm7lvYChnQGLr7mNIHvBUSkly6HA1GrB-zFdPJt1QwUQDL2l1MR9VDqHHuOjURaYSP99E0SL6l3fLIYkEZz33n8M4fzgRH3ntza1QfUGw0GobqnoTk4ILiQ=", "domain": ".tiktok.com", "path": "/"},
  {"name": "tt_session_tlb_tag",      "value": "sttt%7C1%7CpybtDdePiwacpLC6rUvevv________-47B95bNppkUZfGI6Lp0UbHqzkJhOx2dCPRbut4d_Che8%3D",                                                                                               "domain": ".tiktok.com", "path": "/"},
  {"name": "sid_guard",               "value": "a726ed0dd78f8b069ca4b0baad4bdebe%7C1795609849%7C15551999%7CMon%2C+24-May-2027+12%3A30%3A48+GMT",                                                                                              "domain": ".tiktok.com", "path": "/"},
  {"name": "ttwid",                   "value": "1%7CRUishg540tqm-met53xoW8FE5flv73yXgUlBU2smVo0%7C1796994744%7C9e2edc5c77a7d2a027f73ce797feb78cd2744877d26dd4218c3543d0c32f49a0",                                                           "domain": ".tiktok.com", "path": "/"},
  {"name": "uid_tt",                  "value": "2a8e553757909de1f0c8bec086d74619e1454559d89ce0a3152c7f0c5065c84b",                                                                                                                             "domain": ".tiktok.com", "path": "/"},
  {"name": "ssid_ucp_v1",             "value": "1.0.1-KDg4NzNhMjQ5ZmYyZDFmNDQ5MTU2YWZhNzQzMTc3MjdjYTFjM2UzOGMKIQiHiMrmjte0g2sQ-amb2AYYswsgDDDTpZvYBjgIQBJIBBADGgJteSIgYTcyNmVkMGRkNzhmOGIwNjljYTRiMGJhYWQ0YmRlYmUyTgog95rhOxdqeiW0mpyjwshdhn-gDEpfqRbvW70kDZpV5dISIEuRNPm8l1pd3a6jcw4ZX6OHcwi8OPJdwoXGjm4OfhEAGAQiBnRpa3Rvaw", "domain": ".tiktok.com", "path": "/"},
  {"name": "cmpl_token",              "value": "AgQYAPO1_hfkTtK7ODwfZOBdPvFnTZOGhz-2PmCrPVo",                                                                                                                                                "domain": ".tiktok.com", "path": "/"},
  {"name": "multi_sids",              "value": "7712083103607587847%3Aa726ed0dd78f8b069ca4b0baad4bdebe",                                                                                                                                       "domain": ".tiktok.com", "path": "/"},
  {"name": "passport_auth_status",    "value": "6f15170aadebf31ba1c782c6cc0d6d65%2C",                                                                                                                                                         "domain": ".tiktok.com", "path": "/"},
  {"name": "passport_auth_status_ss", "value": "6f15170aadebf31ba1c782c6cc0d6d65%2C",                                                                                                                                                         "domain": ".tiktok.com", "path": "/"},
  {"name": "sessionid",               "value": "a726ed0dd78f8b069ca4b0baad4bdebe",                                                                                                                                                            "domain": ".tiktok.com", "path": "/"},
  {"name": "sessionid_ss",            "value": "a726ed0dd78f8b069ca4b0baad4bdebe",                                                                                                                                                            "domain": ".tiktok.com", "path": "/"},
  {"name": "sid_tt",                  "value": "a726ed0dd78f8b069ca4b0baad4bdebe",                                                                                                                                                            "domain": ".tiktok.com", "path": "/"},
  {"name": "sid_ucp_v1",              "value": "1.0.1-KDg4NzNhMjQ5ZmYyZDFmNDQ5MTU2YWZhNzQzMTc3MjdjYTFjM2UzOGMKIQiHiMrmjte0g2sQ-amb2AYYswsgDDDTpZvYBjgIQBJIBBADGgJteSIgYTcyNmVkMGRkNzhmOGIwNjljYTRiMGJhYWQ0YmRlYmUyTgog95rhOxdqeiW0mpyjwshdhn-gDEpfqRbvW70kDZpV5dISIEuRNPm8l1pd3a6jcw4ZX6OHcwi8OPJdwoXGjm4OfhEAGAQiBnRpa3Rvaw", "domain": ".tiktok.com", "path": "/"},
  {"name": "uid_tt_ss",               "value": "2a8e553757909de1f0c8bec086d74619e1454559d89ce0a3152c7f0c5065c84b",                                                                                                                             "domain": ".tiktok.com", "path": "/"},
  {"name": "tt_chain_token",          "value": "tHBIbLBSXUKYgnh7J9N8Qg==",                                                                                                                                                                   "domain": ".tiktok.com", "path": "/"},
  {"name": "tt_csrf_token",           "value": "1PkxVGtq-RuZ_lwoKQl9rDf2rafqu_aX6xOQ",                                                                                                                                                       "domain": ".tiktok.com", "path": "/"},
  {"name": "s_v_web_id",              "value": "verify_mww3peiv_HX4uch6P_NvlC_4IrX_AQMK_K9w4YsYlj0LM",                                                                                                                                      "domain": ".tiktok.com", "path": "/"},
]

def _load_cookies() -> list:
    if _COOKIES_FILE.exists():
        try:
            c = json.loads(_COOKIES_FILE.read_text())
            print(f"  Loaded {len(c)} cookies from cookies.json")
            return c
        except Exception as e:
            print(f"  ⚠ cookies.json load error: {e} — using hardcoded cookies")
    return HARDCODED_COOKIES

COOKIES = _load_cookies()


# ─── Helpers ──────────────────────────────────────────────────────────────────

def extract_video_id(url: str) -> str:
    m = re.search(r"/video/(\d+)", url)
    if m:
        return m.group(1)
    raise ValueError(f"Cannot extract video ID from: {url}")


def pick_best_url(video_obj: dict) -> tuple[str, str]:
    for key, label in [
        ("download_no_watermark_addr", "no-watermark"),
        ("play_addr_bytevc1",          "bytevc1-HQ"),
        ("play_addr_265",              "h265-HQ"),
        ("play_addr_h264",             "h264"),
        ("play_addr",                  "default"),
    ]:
        urls = video_obj.get(key, {}).get("url_list", [])
        if urls and urls[0]:
            return urls[0], label
    return "", "none"


def download_file(url: str, out: Path, referer: str = "", cookies: list = None) -> bool:
    """Download with proper headers + cookies to bypass CDN 403."""
    # Build cookie header
    cookie_str = ""
    if cookies:
        cookie_str = "; ".join(f"{c['name']}={c['value']}" for c in cookies
                                if c.get('name') and c.get('value'))
    
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/124.0.0.0 Safari/537.36"),
        "Referer":    referer or "https://www.tiktok.com/",
        "Accept":     "video/webm,video/ogg,video/*;q=0.9,application/ogg;q=0.7,audio/*;q=0.6,*/*;q=0.5",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "identity;q=1, *;q=0",
        "Range":      "bytes=0-",
        "Sec-Fetch-Dest": "video",
        "Sec-Fetch-Mode": "no-cors",
        "Sec-Fetch-Site": "cross-site",
    }
    if cookie_str:
        headers["Cookie"] = cookie_str
    
    try:
        print(f"  URL: {url[:90]}...")
        r = requests.get(url, headers=headers, stream=True, timeout=120)
        if r.status_code not in (200, 206):
            print(f"  HTTP {r.status_code}")
            # Try without Range header (some CDNs reject it)
            if "Range" in headers:
                del headers["Range"]
                print(f"  Retrying without Range header...")
                r = requests.get(url, headers=headers, stream=True, timeout=120)
                if r.status_code not in (200, 206):
                    print(f"  HTTP {r.status_code} (retry failed)")
                    return False
        
        total = int(r.headers.get("content-length", 0))
        done  = 0
        with open(out, "wb") as f:
            for chunk in r.iter_content(65536):
                if chunk:
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        pct = done / total * 100
                        print(f"\r  {pct:5.1f}%  {done/1048576:.1f} / {total/1048576:.1f} MB",
                              end="", flush=True)
        print()
        if out.stat().st_size > 10_000:
            print(f"  Saved → {out.resolve()}")
            return True
        print(f"  File too small ({out.stat().st_size} bytes)")
        return False
    except Exception as e:
        print(f"  Error: {e}")
        return False


# ─── Parse helpers ────────────────────────────────────────────────────────────

def _build_result(video_id: str, desc: str, author: str,
                  width: int, height: int, duration: int,
                  best_url: str, h264_url: str = "", h265_url: str = "") -> dict:
    """Build the normalised result dict from any extraction method."""
    result_video = {
        "width": width, "height": height,
        "duration": duration * 1000,
        "no_watermark": 1,
        "download_no_watermark_addr": {"url_list": [best_url]},
        "play_addr":                  {"url_list": [best_url]},
    }
    if h264_url:
        result_video["play_addr_h264"] = {"url_list": [h264_url]}
    if h265_url:
        result_video["play_addr_265"]     = {"url_list": [h265_url]}
        result_video["play_addr_bytevc1"] = {"url_list": [h265_url]}
    return {
        "aweme_id": video_id,
        "desc":     desc,
        "author":   {"unique_id": author},
        "video":    result_video,
    }


def _parse_item_detail(data: dict, video_id: str) -> dict | None:
    """Parse /api/item/detail/ response."""
    item = data.get("itemInfo", {}).get("itemStruct") or data.get("aweme_detail") or data.get("item")
    if not item:
        return None
    return _parse_aweme(item, video_id)


def _parse_aweme(item: dict, video_id: str) -> dict | None:
    """Parse a single aweme/item object from any TikTok API."""
    vid    = item.get("video", {})
    author = item.get("author", {})
    uid    = (author.get("uniqueId") or author.get("unique_id") or
              item.get("author_info", {}).get("unique_id") or "unknown")
    desc   = item.get("desc", "")

    # Try multiple URL sources in priority order
    # 1. bitrateInfo array (highest quality, no watermark)
    best_url = ""
    h264_url = ""
    h265_url = ""

    bitrate_info = vid.get("bitrateInfo") or vid.get("bitrate_info") or []
    if bitrate_info:
        # Sort by quality: h265 > h264, higher bitrate first
        def bi_score(b):
            codec = b.get("CodecType", b.get("codec_type", ""))
            br    = b.get("Bitrate", b.get("bitrate", 0))
            return ({"h265": 2, "bytevc1": 2, "h264": 1}.get(codec, 0), br)
        for b in sorted(bitrate_info, key=bi_score, reverse=True):
            urls = (b.get("PlayAddr", {}).get("UrlList") or
                    b.get("play_addr", {}).get("url_list") or [])
            codec = b.get("CodecType", b.get("codec_type", ""))
            if urls and urls[0]:
                if not best_url:
                    best_url = urls[0]
                if codec in ("h265", "bytevc1") and not h265_url:
                    h265_url = urls[0]
                elif codec == "h264" and not h264_url:
                    h264_url = urls[0]

    # 2. downloadAddr / download_addr
    if not best_url:
        dl = vid.get("downloadAddr") or vid.get("download_addr") or {}
        urls = dl.get("UrlList") or dl.get("url_list") or []
        if urls: best_url = urls[0]

    # 3. playAddr / play_addr
    if not best_url:
        pa = vid.get("playAddr") or vid.get("play_addr") or {}
        urls = pa.get("UrlList") or pa.get("url_list") or []
        if urls: best_url = urls[0]

    # 4. direct string fields
    if not best_url:
        best_url = vid.get("playAddr", "") or vid.get("play_addr", "")

    if not best_url:
        return None

    width    = vid.get("width", 0) or (vid.get("playAddr") or {}).get("Width", 0) or 0
    height   = vid.get("height", 0) or (vid.get("playAddr") or {}).get("Height", 0) or 0
    duration = vid.get("duration", 0)

    print(f"  Author   : @{uid}")
    print(f"  Size     : {width}×{height}  dur={duration}s")
    print(f"  URL      : {best_url[:80]}...")

    return _build_result(video_id, desc, uid, width, height, duration,
                         best_url, h264_url, h265_url)


def _parse_next_data(html: str, video_id: str) -> dict | None:
    """
    Extract video data from __NEXT_DATA__ or SIGI_STATE embedded in page HTML.
    TikTok embeds the full item JSON in the page — no extra network request needed.
    """
    # Try __NEXT_DATA__ (Next.js SSR)
    m = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if m:
        try:
            nd = json.loads(m.group(1))
            # Path: props.pageProps.itemInfo.itemStruct
            item_struct = (nd.get("props", {})
                             .get("pageProps", {})
                             .get("itemInfo", {})
                             .get("itemStruct"))
            if item_struct:
                print("  ✓ Found item in __NEXT_DATA__")
                return _parse_aweme(item_struct, video_id)
        except Exception as e:
            print(f"  __NEXT_DATA__ parse error: {e}")

    # Try SIGI_STATE (older TikTok SSR format)
    m = re.search(r'<script[^>]+id="SIGI_STATE"[^>]*>(.*?)</script>', html, re.DOTALL)
    if m:
        try:
            ss = json.loads(m.group(1))
            # Path: ItemModule.<video_id>
            item_module = ss.get("ItemModule", {})
            item = item_module.get(video_id) or next(iter(item_module.values()), None)
            if item:
                print("  ✓ Found item in SIGI_STATE")
                return _parse_aweme(item, video_id)
        except Exception as e:
            print(f"  SIGI_STATE parse error: {e}")

    # Try __UNIVERSAL_DATA_FOR_REHYDRATION__
    m = re.search(r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>\s*(\{.+?\})\s*</script>', html, re.DOTALL)
    if m:
        try:
            json_str = m.group(1)
            print(f"  → Parsing UNIVERSAL_DATA JSON ({len(json_str)} chars)...")
            ud = json.loads(json_str)
            
            # Debug: show structure
            print(f"  → Keys: {list(ud.keys())}")
            default = ud.get("__DEFAULT_SCOPE__", {})
            print(f"  → __DEFAULT_SCOPE__ keys: {list(default.keys())[:10]}")
            
            # Navigate to default scope → webapp.video-detail → itemInfo
            detail = default.get("webapp.video-detail", {})
            if not detail:
                # Try other possible paths
                for key in default.keys():
                    if "video" in key.lower() or "item" in key.lower():
                        print(f"  → Trying key: {key}")
                        detail = default.get(key, {})
                        if detail:
                            break
            
            if detail:
                print(f"  → video-detail keys: {list(detail.keys())[:10]}")
            
            item = detail.get("itemInfo", {}).get("itemStruct")
            
            if not item:
                # Try direct itemStruct
                item = detail.get("itemStruct")
            
            if not item:
                # Try statusMsg to see if there's an error
                status_msg = detail.get("statusMsg", "")
                status_code = detail.get("statusCode", 0)
                if status_msg or status_code:
                    print(f"  ⚠ statusCode={status_code} statusMsg: {status_msg}")
            
            if item:
                print("  ✓ Found item in __UNIVERSAL_DATA_FOR_REHYDRATION__")
                return _parse_aweme(item, video_id)
            else:
                print(f"  ⚠ No itemStruct found in UNIVERSAL_DATA")
                # Save debug data
                Path("debug_universal_data.json").write_text(json.dumps(ud, indent=2)[:100000])
                print("  → Saved structure to debug_universal_data.json")
        except json.JSONDecodeError as e:
            print(f"  UNIVERSAL_DATA JSON error at pos {e.pos}: {e.msg}")
            Path("debug_universal_raw.txt").write_text(json_str[:50000])
            print("  → Saved raw to debug_universal_raw.txt")
        except Exception as e:
            print(f"  UNIVERSAL_DATA parse error: {e}")
            import traceback
            traceback.print_exc()

    return None


# ─── Main Playwright flow ─────────────────────────────────────────────────────

async def run(video_url: str, video_id: str, headless: bool = True) -> dict | None:
    """
    Strategy:
      1. Navigate to main video page (NOT player embed — it's rate-limited)
      2. Intercept /api/item/detail/ JSON response
      3. If not intercepted, extract __NEXT_DATA__ / SIGI_STATE from HTML
      4. Last resort: capture CDN video URL from network
    """
    captured_item: dict = {}
    cdn_urls: list      = []
    api_done  = asyncio.Event()
    cdn_done  = asyncio.Event()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--autoplay-policy=no-user-gesture-required",
            ],
        )
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
            locale="en-US",
        )
        await ctx.add_cookies(COOKIES)
        page = await ctx.new_page()

        async def on_response(response):
            url = response.url

            # Method 1: intercept /api/item/detail/
            if "/api/item/detail/" in url and not api_done.is_set():
                try:
                    body = await response.json()
                    status = body.get("statusCode", body.get("status_code", 0))
                    print(f"  ✓ /api/item/detail/ → HTTP {response.status}  statusCode={status}")
                    if status == 0:
                        item = _parse_item_detail(body, video_id)
                        if item:
                            captured_item.update(item)
                            api_done.set()
                            return
                    print(f"  raw sample: {json.dumps(body)[:200]}")
                except Exception as e:
                    print(f"  /api/item/detail/ error: {e}")

            # Method 2: intercept /api/item/list/ or other item APIs
            if any(ep in url for ep in ["/api/recommend/item_list/", "/api/item/list/"]) \
                    and not api_done.is_set():
                try:
                    body = await response.json()
                    items = body.get("itemList", [])
                    for it in items:
                        if str(it.get("id", "")) == video_id:
                            item = _parse_aweme(it, video_id)
                            if item:
                                print(f"  ✓ Found in item list")
                                captured_item.update(item)
                                api_done.set()
                                return
                except Exception:
                    pass

            # CDN fallback
            if not cdn_done.is_set():
                if any(x in url for x in ["tiktokcdn.com", "v.tiktok.com", "v19"]):
                    ct = response.headers.get("content-type", "")
                    if "video" in ct or ".mp4" in url or "mime_type=video" in url:
                        cdn_urls.append(url)
                        print(f"  ✓ CDN URL: {url[:80]}")
                        cdn_done.set()

        page.on("response", on_response)

        # ── Step 1: Navigate directly to the main video page ─────────────────
        # Strip query params that can interfere
        clean_url = re.sub(r'\?.*$', '', video_url)
        print(f"  → Loading main video page...")
        await page.goto(clean_url, wait_until="domcontentloaded", timeout=30000)

        # Wait up to 10s for /api/item/detail/ to fire
        try:
            await asyncio.wait_for(api_done.wait(), timeout=10)
        except asyncio.TimeoutError:
            pass

        # ── Step 2: Extract from page HTML (__NEXT_DATA__ / SIGI_STATE) ───────
        if not api_done.is_set():
            print("  → Extracting from page HTML...")
            html = await page.content()
            
            # Save full HTML for inspection
            Path("debug_full_page.html").write_text(html)
            print(f"  → Saved full HTML to debug_full_page.html ({len(html)} bytes)")
            
            # Debug: check what's actually in the HTML
            if "__NEXT_DATA__" in html:
                print("  ✓ __NEXT_DATA__ found in HTML")
            elif "SIGI_STATE" in html:
                print("  ✓ SIGI_STATE found in HTML")
            elif "__UNIVERSAL_DATA_FOR_REHYDRATION__" in html:
                print("  ✓ __UNIVERSAL_DATA_FOR_REHYDRATION__ found in HTML")
                # Extract a sample to see the format
                idx = html.find("__UNIVERSAL_DATA_FOR_REHYDRATION__")
                sample = html[idx:idx+500]
                print(f"  Sample: {sample[:200]}")
            elif "captcha" in html.lower() or "verify" in html.lower():
                print("  ⚠ CAPTCHA/verify detected in HTML")
            else:
                print(f"  ⚠ No known data structures in HTML ({len(html)} bytes)")
            
            item = _parse_next_data(html, video_id)
            if item:
                captured_item.update(item)
                api_done.set()

        # ── Step 3: Wait a bit more for lazy API calls ────────────────────────
        if not api_done.is_set():
            print("  → Waiting for deferred API calls (5s)...")
            await page.wait_for_timeout(5000)
            try:
                await asyncio.wait_for(api_done.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

        # ── Step 4: CDN fallback ──────────────────────────────────────────────
        if not api_done.is_set():
            print("  → Triggering video play for CDN capture...")
            await page.evaluate("""
                const v = document.querySelector('video');
                if (v) { v.muted = true; v.play(); }
            """)
            try:
                await asyncio.wait_for(cdn_done.wait(), timeout=10)
            except asyncio.TimeoutError:
                print("  ⚠ CDN URL not captured")

        await browser.close()

    if captured_item:
        return captured_item

    if cdn_urls:
        print(f"  Using CDN URL as fallback")
        return _build_result(video_id, "", "unknown", 1080, 1920, 0, cdn_urls[0])

    return None


# ─── Entry point ──────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  TikTok Downloader  (Playwright + APK RE v48.0.1)")
    print("=" * 60)

    # Check for --visible flag
    visible = "--visible" in sys.argv
    if visible:
        sys.argv.remove("--visible")
        print("\n  Running in VISIBLE mode (non-headless)\n")

    if len(sys.argv) > 1:
        video_url = sys.argv[1].strip()
    else:
        try:
            video_url = input("\nPaste TikTok video URL: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            sys.exit(0)

    if not video_url:
        print("No URL provided.")
        sys.exit(1)

    # Resolve short URLs
    if "vm.tiktok.com" in video_url or "vt.tiktok.com" in video_url:
        import urllib.request
        try:
            req = urllib.request.Request(video_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                video_url = r.url
        except Exception:
            pass

    print(f"\nURL: {video_url}")
    video_id = extract_video_id(video_url)
    print(f"ID : {video_id}\n")

    print("[1/3] Launching {'visible' if not visible else 'headless'} Chromium...")
    item = asyncio.run(run(video_url, video_id, headless=not visible))

    if not item:
        print("\n✗ Could not extract video data.")
        sys.exit(1)

    vid   = item.get("video", {})
    auth  = item.get("author", {}).get("unique_id", "unknown")
    desc  = item.get("desc", "")[:70]

    print(f"\n[2/3] Metadata:")
    print(f"  Author  : @{auth}")
    print(f"  Caption : {desc}")

    dl_url, label = pick_best_url(vid)
    if not dl_url:
        print("✗ No playable URL found.")
        sys.exit(1)

    safe_auth = re.sub(r"[^\w]", "_", auth)
    out_path  = Path(f"tiktok_{safe_auth}_{video_id}.mp4")

    print(f"\n[3/3] Downloading [{label}]")
    ok = download_file(dl_url, out_path, referer=video_url, cookies=COOKIES)

    if not ok:
        print("Primary URL failed — trying fallbacks...")
        for key in ("play_addr_h264", "play_addr_265", "play_addr"):
            urls = vid.get(key, {}).get("url_list", [])
            if urls and urls[0] and urls[0] != dl_url:
                print(f"Trying [{key}]")
                ok = download_file(urls[0], out_path, referer=video_url, cookies=COOKIES)
                if ok:
                    break

    if ok:
        mb = out_path.stat().st_size / 1_048_576
        print(f"\n✓ Done — {mb:.1f} MB → {out_path.resolve()}")
    else:
        print("\n✗ Download failed.")
        sys.exit(1)

    try:
        again = input("\nDownload another? (URL or Enter to quit): ").strip()
        if again:
            sys.argv = [sys.argv[0], again]
            main()
    except (EOFError, KeyboardInterrupt):
        print("\nDone.")


if __name__ == "__main__":
    main()
