#!/usr/bin/env bash
# ai-bar .deb 빌드 스크립트
#   사용:  ./packaging/build_deb.sh          (VERSION=1.2.2)
#          VERSION=1.2.3 ./packaging/build_deb.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PKG="ai-bar"
VERSION="${VERSION:-1.2.2}"
STAGE="$ROOT/build/deb"
OUT="$ROOT/${PKG}_${VERSION}_all.deb"

command -v dpkg-deb >/dev/null 2>&1 || { echo "dpkg-deb 가 필요합니다 (sudo apt install dpkg-dev)" >&2; exit 1; }

rm -rf "$STAGE"
install -d "$STAGE/DEBIAN" \
           "$STAGE/usr/bin" \
           "$STAGE/usr/share/$PKG" \
           "$STAGE/usr/share/applications" \
           "$STAGE/usr/share/icons/hicolor/256x256/apps" \
           "$STAGE/usr/share/doc/$PKG"

# 본체 + 런처 + 데스크톱 엔트리 + 아이콘
install -m 0755 ai_bar.py                          "$STAGE/usr/share/$PKG/ai_bar.py"
install -m 0755 packaging/launcher.sh              "$STAGE/usr/bin/ai-bar"
install -m 0644 packaging/ai-bar.desktop           "$STAGE/usr/share/applications/ai-bar.desktop"
python3 packaging/make_icon.py "$STAGE/usr/share/icons/hicolor/256x256/apps/ai-bar.png" >/dev/null

# 문서/라이선스
install -m 0644 README.md LICENSE                  "$STAGE/usr/share/doc/$PKG/"
install -m 0644 packaging/copyright                "$STAGE/usr/share/doc/$PKG/copyright"
install -m 0755 packaging/postinst                 "$STAGE/DEBIAN/postinst"

# control 파일 생성
SIZE=$(du -sk "$STAGE" | cut -f1)
sed -e "s/@VERSION@/$VERSION/g" -e "s/@INSTALLED_SIZE@/$SIZE/g" packaging/control.in > "$STAGE/DEBIAN/control"
chmod 0644 "$STAGE/DEBIAN/control"
find "$STAGE" -type d -exec chmod 0755 {} +
find "$STAGE" -type f -exec chmod go-w {} +

# 빌드
if dpkg-deb --help 2>&1 | grep -q -- '--root-owner-group'; then
    dpkg-deb --root-owner-group --build "$STAGE" "$OUT"
else
    dpkg-deb --build "$STAGE" "$OUT"
fi

echo
echo "빌드 완료: $OUT"
ls -lh "$OUT"
