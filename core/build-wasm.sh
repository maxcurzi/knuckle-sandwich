#!/bin/sh
# Rust core -> studio/src/core/knuckle_core.wasm (SIMD, no JavaScript glue needed)
set -e
cd "$(dirname "$0")"
cargo build --release --lib --target wasm32-unknown-unknown -j "${JOBS:-4}"
IN=target/wasm32-unknown-unknown/release/knuckle_core.wasm
OUT=../studio/src/core/knuckle_core.wasm
OPT="${WASM_OPT:-$HOME/emsdk/upstream/bin/wasm-opt}"
if [ -x "$OPT" ]; then "$OPT" -O3 --enable-simd --enable-bulk-memory --enable-nontrapping-float-to-int --enable-sign-ext --enable-mutable-globals -o "$OUT" "$IN"; else cp "$IN" "$OUT"; fi
ls -l "$OUT"
