#!/bin/bash
# 유튜브 댓글 추첨기 실행: 주소창 없는 앱 창으로 엽니다. (더블클릭)
DIR="$(cd "$(dirname "$0")" && pwd)"
# 로컬 서버를 띄우면 AI 검사까지 쓸 수 있고, 실패하면 파일로 바로 엽니다 (AI 검사만 빠짐).
if ! URL="$(python3 "$DIR/server.py" --ensure 2>/dev/null)"; then
  URL="file://$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$DIR/index.html" 2>/dev/null || echo "$DIR/index.html")"
fi
for app in "Google Chrome" "Microsoft Edge" "Brave Browser" "Chromium"; do
  if open -Ra "$app" 2>/dev/null; then
    open -na "$app" --args --app="$URL" --window-size=1360,900
    exit 0
  fi
done
open "$URL"
