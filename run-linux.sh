#!/bin/bash
# 유튜브 댓글 추첨기 실행: 주소창 없는 앱 창으로 엽니다.
DIR="$(cd "$(dirname "$0")" && pwd)"
# 로컬 서버를 띄우면 AI 검사까지 쓸 수 있고, 실패하면 파일로 바로 엽니다 (AI 검사만 빠짐).
if ! URL="$(python3 "$DIR/server.py" --ensure)"; then
  echo
  echo "⚠ 위 이유로 AI 기능 없이 파일로 엽니다."
  URL="file://$DIR/index.html"
fi
for b in google-chrome google-chrome-stable chromium chromium-browser microsoft-edge brave-browser; do
  if command -v "$b" >/dev/null 2>&1; then
    nohup "$b" --app="$URL" --window-size=1360,900 >/dev/null 2>&1 &
    exit 0
  fi
done
xdg-open "$URL"
