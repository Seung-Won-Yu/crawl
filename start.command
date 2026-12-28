#!/bin/sh
# macOS에서 더블클릭하면 설치부터 서버 켜기까지 한다 (자세한 내용은 start.py)
cd "$(dirname "$0")" || exit 1
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python이 없습니다. https://www.python.org/downloads/ 에서 3.12를 설치한 뒤 다시 실행하세요."
  exit 1
fi
exec python3 start.py
