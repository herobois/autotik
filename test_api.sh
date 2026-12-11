#!/bin/bash
# Test API endpoints locally

API_URL="http://localhost:8000"

echo "Testing TikTok Automation API"
echo "=============================="
echo

# 1. Health check
echo "1. Health Check"
curl -s "$API_URL/health" | python -m json.tool
echo
echo

# 2. Download single video
echo "2. Download Single Video"
curl -s -X POST "$API_URL/download" \
  -H "Content-Type: application/json" \
  -d '{
    "video_url": "https://www.tiktok.com/@nishapaudelkarki09/video/7717986509525126407"
  }' | python -m json.tool
echo
echo

# 3. Start profile automation
echo "3. Start Profile Automation"
JOB_RESPONSE=$(curl -s -X POST "$API_URL/profile/automate" \
  -H "Content-Type: application/json" \
  -d '{
    "profile_url": "https://www.tiktok.com/@nishapaudelkarki09",
    "max_videos": 2
  }')

echo "$JOB_RESPONSE" | python -m json.tool
JOB_ID=$(echo "$JOB_RESPONSE" | python -c "import sys, json; print(json.load(sys.stdin)['job_id'])")
echo
echo

# 4. Check job status
echo "4. Check Job Status"
sleep 5
curl -s "$API_URL/jobs/$JOB_ID" | python -m json.tool
echo
