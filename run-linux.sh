#!/bin/bash
# 유튜브 댓글 추첨기 실행: 주소창 없는 앱 창으로 엽니다.
DIR="$(cd "$(dirname "$0")" && pwd)"
URL="file://$DIR/index.html"
for b in google-chrome google-chrome-stable chromium chromium-browser microsoft-edge brave-browser; do
  if command -v "$b" >/dev/null 2>&1; then
    nohup "$b" --app="$URL" --window-size=1360,900 >/dev/null 2>&1 &
    exit 0
  fi
done
xdg-open "$DIR/index.html"
