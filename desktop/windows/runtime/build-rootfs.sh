#!/usr/bin/env bash
# Build the Windows x64 WSL runtime on an x86-64 Linux host.
set -euo pipefail

runtime=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$runtime/../../.." && pwd)
out="$repo/target/windows-runtime"
stage="$out/rootfs-stage"
cache="$out/cache"
archive="$cache/ubuntu-base-26.04.1-base-amd64.tar.gz"
digest=a496a960472ce474a59590b8987d3a1135d3cbef1991f3b1abe8cacfea8bf85a
if [[ $(uname -m) != x86_64 || $(uname -s) != Linux ]]; then
    echo 'Build the WSL x64 image on an x86-64 Linux host.' >&2
    exit 1
fi
if [[ ${1:-} != "" && ${1:-} != "--clean" ]] || (( $# > 1 )); then
    echo "Usage: $0 [--clean]" >&2
    exit 2
fi
mkdir -p "$cache"
exec 9>"$out/build.lock"
flock 9

inside() {
    unshare --propagation private --user --map-root-user --mount --pid --fork \
        "$runtime/in-rootfs.sh" "$stage" "$@"
}

if [[ ${1:-} == "--clean" || ! -f "$stage/.liquid-runtime-prepared" ]]; then
    if [[ ! -f "$archive" ]]; then
        curl --fail --silent --show-error --location --retry 3 \
            https://cdimage.ubuntu.com/ubuntu-base/releases/26.04/release/ubuntu-base-26.04.1-base-amd64.tar.gz \
            -o "$archive.tmp"
        mv -- "$archive.tmp" "$archive"
    fi
    printf '%s  %s\n' "$digest" "$archive" | sha256sum --check
    rm -rf -- "$stage"
    mkdir "$stage"
    tar --extract --gzip --file "$archive" --directory "$stage" --no-same-owner --same-permissions
    install -m755 "$runtime/prepare-rootfs.sh" "$stage/tmp/prepare-rootfs.sh"
    inside /tmp/prepare-rootfs.sh
    rm -- "$stage/tmp/prepare-rootfs.sh"
    touch "$stage/.liquid-runtime-prepared"
fi

cd -- "$repo"
rustflags=(
    "--remap-path-prefix=$repo=/usr/src/liquid-slicer"
    "--remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/usr/src/cargo"
    "--remap-path-prefix=${RUSTUP_HOME:-$HOME/.rustup}=/usr/src/rustup"
)
CARGO_ENCODED_RUSTFLAGS=$(IFS=$'\x1f'; echo "${rustflags[*]}") \
    CARGO_TARGET_DIR="$repo/target" cargo build --locked --release --target x86_64-unknown-linux-gnu
build="$stage/tmp/liquid-runtime"
mkdir -p "$build/source"
trap 'rm -rf -- "$build"' EXIT
install -m 755 target/x86_64-unknown-linux-gnu/release/liquid-slicer-engine "$build/engine"
install -m 644 "$runtime/constraints.txt" "$build/constraints.txt"
tar --exclude='.*' --exclude=__pycache__ --exclude='*.pyc' --create --file - \
    Cargo.toml Cargo.lock LICENSE THIRD_PARTY.md README.md src desktop tests docs install.sh \
    | tar --extract --file - --directory "$build/source" --no-same-owner --same-permissions
inside /tmp/liquid-runtime/source/desktop/windows/runtime/install-app.sh
rm -rf -- "$build"
trap - EXIT
python3 "$runtime/pack-rootfs.py" "$archive" "$stage" "$out/rootfs.tar.gz"
