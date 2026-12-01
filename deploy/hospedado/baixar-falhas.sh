#!/usr/bin/env bash
# Traz para a máquina local as falhas registradas no Guaraci hospedado
# (coletas, estimativas e rotas, com traceback), para a bateria de correções.
#
# Uso: GUARACI_SSH=usuario@servidor [GUARACI_SSH_PORT=22] bash deploy/hospedado/baixar-falhas.sh [dias]
# Grava em data/falhas/falhas-AAAAMMDD-HHMM.json (data/ não vai para o git).
set -euo pipefail

DAYS="${1:-30}"
: "${GUARACI_SSH:?Defina GUARACI_SSH=usuario@servidor}"
PORT="${GUARACI_SSH_PORT:-22}"
DEST_DIR="${GUARACI_FALHAS_DIR:-data/falhas}"
mkdir -p "$DEST_DIR"
DEST="$DEST_DIR/falhas-$(date +%Y%m%d-%H%M).json"

ssh -p "$PORT" "$GUARACI_SSH" \
  "set -a; . \"\$HOME/guaraci.env\"; set +a; \"\$HOME/guaraci/.venv/bin/guaraci\" admin errors --days $((DAYS)) --json -" \
  > "$DEST"
echo "Falhas dos últimos $DAYS dias em $DEST"
