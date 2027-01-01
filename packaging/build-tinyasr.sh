#!/usr/bin/env bash
# Build once for a source checkout or into the Debian staging directory.
set -euo pipefail
revision=82df8aaa266baacd80f54f80459028dd24e55b31
out=${1:-"$(dirname "$0")/../tinyasr"}
mkdir -p "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ -n ${TINYASR_SOURCE:-} ]]; then
    cd "$TINYASR_SOURCE"
    [[ $(git rev-parse HEAD) == "$revision" ]] || { echo "Expected TinyASR $revision" >&2; exit 1; }
else
    cd "$work"
    git init -q
    git remote add origin https://github.com/dkaraush/tinyasr.git
    git sparse-checkout set --no-cone '/src/' '/Cargo.toml' '/LICENSE' '/models/en-ru-uk.tzf.gz' '/models/hi-mr-ur.tzf.gz' '/models/silero_vad.onnx.gz' '/models/tinylid.bin.gz'
    git fetch --depth=1 --filter=blob:none origin "$revision"
    git checkout -q --detach FETCH_HEAD
fi
cargo rustc --offline --release --features c-api --lib --crate-type cdylib --target-dir "$work/target"
install -m 644 "$work/target/release/libtinyasr.so" LICENSE "$out/"
for file in en-ru-uk.tzf hi-mr-ur.tzf silero_vad.onnx tinylid.bin; do
    gzip -dc "models/$file.gz" > "$out/$file"
done
