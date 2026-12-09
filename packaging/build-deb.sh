#!/bin/sh
# Build the Debian package from a clean source tree.
#
#   sh packaging/build-deb.sh
#
# The output is dist/lingua-lab_<version>_all.deb. No network access and no
# Python package installation is needed: the package ships source that runs on
# the distribution's python3 plus python3-tk.
set -eu
cd -- "$(dirname -- "$0")/.."
root=$(mktemp -d)
chmod 755 "$root"
trap 'rm -rf -- "$root"' EXIT

version=$(sed -n 's/^version = "\([^"]*\)"/\1/p' pyproject.toml | head -n1)
[ -n "$version" ] || { echo "build-deb: could not read the version from pyproject.toml" >&2; exit 1; }

app="$root/usr/share/lingua-lab"
install -d "$root/DEBIAN" "$app/decks"
install -m644 lingua_lab.py engines.py lessons.py README.md "$app/"
if [ -f docs/SETUP.md ]; then install -m644 docs/SETUP.md "$app/SETUP.md"; fi
cp -R core engine ui server "$app/"
find "$app" -name '__pycache__' -prune -exec rm -rf -- {} +
for deck in decks/*.json; do
    [ -e "$deck" ] || continue
    install -m644 "$deck" "$app/decks/"
done
install -D -m755 packaging/lingua-lab "$root/usr/bin/lingua-lab"
install -D -m755 packaging/lingua-lab-shortcut "$root/usr/bin/lingua-lab-shortcut"
install -D -m644 packaging/lingua-lab.desktop "$root/usr/share/applications/lingua-lab.desktop"
install -D -m644 packaging/lingua-lab.svg "$root/usr/share/icons/hicolor/scalable/apps/lingua-lab.svg"

cat > "$root/DEBIAN/control" <<EOF
Package: lingua-lab
Version: $version
Architecture: all
Section: education
Priority: optional
Maintainer: Lingua Lab <lingua-lab@users.noreply.github.com>
Depends: python3 (>= 3.10), python3-tk
Recommends: xdg-user-dirs, ffmpeg, espeak-ng, python3-fastapi, python3-uvicorn
Description: native desktop language tutor and offline practice
 Practice languages with local LM Studio or Ollama models, or use built-in
 starter flashcards and quizzes without a model. No browser required.
EOF

mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/lingua-lab_${version}_all.deb"
printf 'Built dist/lingua-lab_%s_all.deb\n' "$version"
