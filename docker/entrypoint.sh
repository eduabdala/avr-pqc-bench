#!/usr/bin/env bash
set -euo pipefail

_ORIG_HOME="${HOME:-}"
_ORIG_TMPDIR="${TMPDIR:-/tmp}"

# Carrega o ambiente exato do devShell definido em src/flake.nix
set +u
# shellcheck disable=SC1091
source /opt/avr-pqc-env.sh
set -u

# Restaura HOME e TMPDIR graváveis (necessário com rootless Podman e --user em Docker)
if [ -n "$_ORIG_HOME" ] && [ -w "$_ORIG_HOME" ]; then
  export HOME="$_ORIG_HOME"
else
  export HOME=/tmp/avr-pqc-home
  mkdir -p "$HOME"
fi

unset NIX_BUILD_TOP TEMP TEMPDIR TMP 2>/dev/null || true
export TMPDIR="$_ORIG_TMPDIR"
mkdir -p "$TMPDIR"

export XDG_CACHE_HOME="${XDG_CACHE_HOME:-/tmp/avr-pqc-cache}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-/tmp/avr-pqc-mpl}"
mkdir -p "$XDG_CACHE_HOME" "$MPLCONFIGDIR" /tmp/avr-pqc-fontcache

# Evita aviso de safe.directory quando o repositório do host tem outro UID
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0=safe.directory
export GIT_CONFIG_VALUE_0='*'

export PATH="/usr/local/bin:/nix/var/nix/profiles/extra-tools/bin:$PATH"

if [ "$#" -eq 0 ]; then
  if [ -t 0 ]; then
    echo "avr-pqc-bench container — ambiente Nix (src/flake.nix + Chromium/Marp)"
    echo "  snakemake -j1               # firmwares + catálogo + prepare + analise.html"
    echo "  snakemake -j1 slides        # slides Marp (PDF + HTML)"
    echo "  snakemake -j1 paper         # paper em inglês (docs/build/paper/main.pdf)"
    echo "  snakemake -j1 paper_pt      # paper em português (docs/build/paper/main_pt.pdf)"
  fi
  exec bash
else
  exec "$@"
fi
