#!/bin/sh
exec /nix/var/nix/profiles/extra-tools/bin/chromium \
  --no-sandbox \
  --disable-dev-shm-usage \
  --disable-gpu \
  "$@"
