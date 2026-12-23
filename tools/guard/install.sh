#!/bin/sh
# Turn the guard on in this clone: fetch a pinned gitleaks into .tools/ and point git at .githooks/.
set -eu
cd "$(git rev-parse --show-toplevel)"
V=8.30.1
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) A=linux_x64 ;;
  Linux-aarch64) A=linux_arm64 ;;
  Darwin-arm64) A=darwin_arm64 ;;
  Darwin-x86_64) A=darwin_x64 ;;
  *) echo "Install gitleaks $V yourself: https://github.com/gitleaks/gitleaks"; exit 1 ;;
esac
mkdir -p .tools/gitleaks
if [ "$(.tools/gitleaks/gitleaks version 2>/dev/null || true)" != "$V" ]; then
  T=$(mktemp -d)
  F="gitleaks_${V}_$A.tar.gz"
  curl -fsSL -o "$T/$F" "https://github.com/gitleaks/gitleaks/releases/download/v$V/$F"
  WANT=$(grep " $F\$" tools/guard/gitleaks.sha256 | cut -d' ' -f1)
  GOT=$( (sha256sum "$T/$F" 2>/dev/null || shasum -a 256 "$T/$F") | cut -d' ' -f1)
  if [ -z "$WANT" ] || [ "$WANT" != "$GOT" ]; then
    echo "gitleaks checksum does not match, stopping"
    rm -r "$T"
    exit 1
  fi
  tar -xzf "$T/$F" -C .tools/gitleaks gitleaks
  rm -r "$T"
fi
git config core.hooksPath .githooks
echo "Guard is on. Optional private list: git config knuckle.privateTerms ~/.config/private-terms.txt"
