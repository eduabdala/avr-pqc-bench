#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
IMAGE="${AVR_PQC_IMAGE:-avr-pqc-bench:latest}"

pick_runtime() {
  if [ -n "${CONTAINER_CMD:-}" ]; then
    echo "$CONTAINER_CMD"
  elif command -v podman >/dev/null 2>&1; then
    echo "podman"
  elif command -v docker >/dev/null 2>&1; then
    echo "docker"
  else
    echo "Erro: nem podman nem docker encontrados no PATH." >&2
    exit 1
  fi
}

RT="$(pick_runtime)"

usage() {
  cat <<'EOF'
Uso: ./docker/run.sh [--usb] [comando...]

Subcomandos especiais:
  build             Constrói (ou atualiza) a imagem local avr-pqc-bench:latest
  ci                Executa exatamente o pipeline completo do GitHub Actions:
                      snakemake -j1 && snakemake -j1 slides && snakemake -j1 paper && snakemake -j1 paper_pt
  shell | (vazio)   Abre um bash interativo dentro do container em /work
  --usb             Repassa dispositivos USB/serial (/dev/ttyACM0, /dev/bus/usb) para bancada real

Exemplos:
  ./docker/run.sh build
  ./docker/run.sh ci
  ./docker/run.sh snakemake -j1 analysis
  ./docker/run.sh snakemake -j1 paper paper_pt
  ./docker/run.sh --usb snakemake -j1 osc_check
EOF
}

USB_ARGS=()
if [ "${1:-}" = "--usb" ]; then
  shift
  USB_ARGS+=(--privileged -v /dev/bus/usb:/dev/bus/usb)
  for dev in /dev/ttyACM* /dev/ttyUSB* /dev/usbtmc*; do
    [ -e "$dev" ] && USB_ARGS+=(--device "$dev")
  done
fi

case "${1:-}" in
  -h|--help|help)
    usage
    exit 0
    ;;
  build)
    shift
    exec "$RT" build -t "$IMAGE" "$@" "$REPO_ROOT"
    ;;
esac

if ! "$RT" image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Imagem '$IMAGE' não encontrada localmente. Construindo primeiro..."
  "$RT" build -t "$IMAGE" "$REPO_ROOT"
fi

USER_ARGS=()
if "$RT" --version 2>/dev/null | grep -qi podman; then
  USER_ARGS+=(--security-opt label=disable)
else
  USER_ARGS+=(-u "$(id -u):$(id -g)")
fi

TTY_ARGS=()
if [ -t 0 ] && [ -t 1 ]; then
  TTY_ARGS+=(-it)
fi

case "${1:-}" in
  ""|shell)
    exec "$RT" run --rm "${TTY_ARGS[@]}" "${USER_ARGS[@]}" "${USB_ARGS[@]}" \
      -v "$REPO_ROOT:/work" -w /work "$IMAGE" bash
    ;;
  ci)
    exec "$RT" run --rm "${TTY_ARGS[@]}" "${USER_ARGS[@]}" "${USB_ARGS[@]}" \
      -v "$REPO_ROOT:/work" -w /work "$IMAGE" \
      bash -euo pipefail -c 'snakemake -j1 && snakemake -j1 slides && snakemake -j1 paper && snakemake -j1 paper_pt'
    ;;
  *)
    exec "$RT" run --rm "${TTY_ARGS[@]}" "${USER_ARGS[@]}" "${USB_ARGS[@]}" \
      -v "$REPO_ROOT:/work" -w /work "$IMAGE" "$@"
    ;;
esac
