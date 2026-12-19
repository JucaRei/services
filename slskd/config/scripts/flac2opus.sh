#!/bin/sh
set -eu

SRC_ROOT="/app/downloads"
DST_ROOT="/app/library"
BITRATE="${OPUS_BITRATE:-128k}"

# Extrai o diretório baixado do JSON enviado pelo slskd no evento
# DownloadDirectoryComplete. Trate o conteúdo como dado não confiável.
DIR="$(printf '%s' "${SLSKD_SCRIPT_DATA:-}" | jq -r '.localDirectoryName // empty')"

# Só processa caminhos dentro da árvore de downloads.
case "$DIR" in
  "$SRC_ROOT"/*) ;;
  *) exit 0 ;;
esac
[ -d "$DIR" ] || exit 0

LIST_FILE="$(mktemp /tmp/flac2opus.XXXXXX)"
TMP_FILE=""

cleanup() {
  rm -f "$LIST_FILE"
  [ -z "$TMP_FILE" ] || rm -f "$TMP_FILE"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

is_valid_opus() {
  [ -s "$1" ] || return 1

  codec="$(ffprobe -v error -select_streams a:0 \
    -show_entries stream=codec_name -of default=noprint_wrappers=1:nokey=1 \
    "$1" 2>/dev/null || true)"
  [ "$codec" = "opus" ] || return 1

  duration="$(ffprobe -v error -select_streams a:0 \
    -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 \
    "$1" 2>/dev/null || true)"
  [ -n "$duration" ] && [ "$duration" != "N/A" ] || return 1
  awk -v d="$duration" 'BEGIN { exit !(d > 0) }'
}

find "$DIR" -type f -iname '*.flac' > "$LIST_FILE"

while IFS= read -r file; do
  rel="${file#"$SRC_ROOT"/}"
  out="$DST_ROOT/${rel%.*}.opus"
  mkdir -p "$(dirname "$out")"

  # Se o .opus já existir e for um Opus válido, apenas remove o .flac residual
  # (idempotência em reexecuções do evento).
  if is_valid_opus "$out"; then
    rm -f "$file"
    continue
  fi

  # Converte para um temporário no mesmo diretório de destino (mv atômico).
  TMP_FILE="${out}.tmp.$$.opus"
  if ffmpeg -nostdin -loglevel error -y -i "$file" \
      -map 0:a:0 -c:a libopus -b:a "$BITRATE" -vbr on -compression_level 10 \
      -map_metadata 0 "$TMP_FILE" \
    && is_valid_opus "$TMP_FILE"; then
    # Só substitui o destino e apaga o FLAC original após validar o temporário.
    mv "$TMP_FILE" "$out"
    TMP_FILE=""
    rm -f "$file"
  else
    rm -f "$TMP_FILE"
    TMP_FILE=""
    # Remove diretórios vazios criados no destino por uma conversão falha.
    parent="$(dirname "$out")"
    while [ "$parent" != "$DST_ROOT" ] && rmdir "$parent" 2>/dev/null; do
      parent="$(dirname "$parent")"
    done
  fi
done < "$LIST_FILE"

# Limpa diretórios vazios dentro da pasta do download (sem apagar a raiz
# /app/downloads). Se o diretório baixado ficar vazio, ele também é removido.
if [ "$DIR" != "$SRC_ROOT" ]; then
  find "$DIR" -depth -type d -empty -delete
fi
