#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ $(uname -m) == x86_64 ]]
version=$(/usr/bin/python3.14 -c 'import tomllib;print(tomllib.load(open("Cargo.toml","rb"))["package"]["version"])')
name="Liquid-Slicer-$version-x86_64.AppImage"
mkdir -p dist
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
root="$work/AppDir"
lib="$root/usr/lib"
app="$lib/liquid-slicer"
mkdir -p "$root/usr/bin" "$app" "$lib/typelibs" "$lib/packages" "$root/usr/share/doc"
install -m755 packaging/appimage/AppRun "$root/"
install -m644 packaging/appimage/liquid-slicer.desktop "$root/"
install -m644 desktop/liquid-slicer-yaru.png "$root/liquid-slicer.png"
ln -s liquid-slicer.png "$root/.DirIcon"
install -Dm644 "$root/liquid-slicer.png" "$root/usr/share/icons/hicolor/256x256/apps/liquid-slicer.png"
install -Dm644 "$root/liquid-slicer.desktop" "$root/usr/share/applications/liquid-slicer.desktop"
ln -s ../../AppRun "$root/usr/bin/liquid-slicer"
desktop-file-validate "$root/liquid-slicer.desktop"
install -m755 /usr/bin/python3.14 "$root/usr/bin/"
cp -a /usr/lib/python3.14 "$lib/"
cp -a /usr/lib/python3/dist-packages/{gi,cairo} "$lib/packages/"
for pkg in python3.14-minimal libpython3.14-stdlib python3-gi python3-cairo gir1.2-webkit-6.0 gir1.2-gtk-4.0 gir1.2-adw-1; do
    if [[ -f /usr/share/doc/$pkg/copyright ]]; then
        install -Dm644 "/usr/share/doc/$pkg/copyright" "$root/usr/share/doc/$pkg/copyright"
    fi
done
IFS=: read -ra typelib_dirs <<< "${GI_TYPELIB_PATH:-}"
for dir in /usr/lib/x86_64-linux-gnu/girepository-1.0 "${typelib_dirs[@]}"; do
    [[ -d $dir ]] || continue
    cp -L "$dir"/*.typelib "$lib/typelibs/"
done
test -f "$lib/typelibs/WebKit-6.0.typelib"
"${PYTHON:-/usr/bin/python3.14}" -m pip install --quiet --isolated --no-compile --only-binary=:all: \
    --target "$lib/packages" -r packaging/appimage/requirements.txt
install -m644 packaging/appimage/launch.py tests/smoke_desktop_runtime.py "$lib/"
install -m644 desktop/*.py desktop/{printers,resins}.json desktop/liquid-slicer-yaru.png LICENSE THIRD_PARTY.md "$app/"
install -m755 target/release/liquid-slicer-engine "$app/"
/usr/bin/python3.14 desktop/build_assets.py "$app/desktop.html"
git archive --format=tar.gz HEAD -o "$app/source.tar.gz"
# Type 2 runtime + SquashFS. Never execute an unchecked download.
image="$work/$name"
curl -fsSL --retry 3 https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64 -o "$image"
printf '%s  %s\n' 2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d "$image" | sha256sum -c -
chmod 755 "$image"
offset=$(stat -c %s "$image")
mksquashfs "$root" "$work/body" -noappend -all-root -no-progress -comp zstd -b 1M -wildcards -e '... __pycache__' '... *.pyc'
# Preserve the runtime ELF header and append the filesystem verbatim.
cat "$work/body" >> "$image"
[[ $("$image" --appimage-offset) == "$offset" ]]
"$image" --appimage-extract-and-run --version | grep -F " $version"
mv "$image" dist/
(cd dist && sha256sum "$name" > "$name.sha256")
