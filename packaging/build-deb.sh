#!/bin/sh
set -eu
cd -- "$(dirname -- "$0")/.."
root=$(mktemp -d)
chmod 755 "$root"
trap 'rm -rf -- "$root"' EXIT
install -d "$root/DEBIAN" "$root/usr/share/lingua-lab"
install -m644 lingua_lab.py engines.py lessons.py README.md "$root/usr/share/lingua-lab/"
install -D -m755 packaging/lingua-lab "$root/usr/bin/lingua-lab"
install -D -m644 packaging/lingua-lab.desktop "$root/usr/share/applications/lingua-lab.desktop"
install -D -m644 packaging/lingua-lab.svg "$root/usr/share/icons/hicolor/scalable/apps/lingua-lab.svg"
cat > "$root/DEBIAN/control" <<'EOF'
Package: lingua-lab
Version: 0.1.0
Architecture: all
Section: education
Priority: optional
Maintainer: Lingua Lab <lingua-lab@users.noreply.github.com>
Depends: python3 (>= 3.10), python3-tk
Description: native desktop language tutor and offline practice
 Practice languages with local LM Studio or Ollama models, or use built-in
 starter flashcards and quizzes without a model. No browser required.
EOF
mkdir -p dist
dpkg-deb --root-owner-group --build "$root" dist/lingua-lab_0.1.0_all.deb
