#!/bin/bash
# 유튜브 댓글 추첨기 실행: 주소창 없는 앱 창으로 엽니다. (더블클릭)
DIR="$(cd "$(dirname "$0")" && pwd)"
URL="file://$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$DIR/index.html" 2>/dev/null || echo "$DIR/index.html")"
for app in "Google Chrome" "Microsoft Edge" "Brave Browser" "Chromium"; do
  if open -Ra "$app" 2>/dev/null; then
    open -na "$app" --args --app="$URL" --window-size=1360,900
    exit 0
  fi
done
open "$DIR/index.html"
