#!/bin/sh
set -eu

SRC_ROOT="/app/downloads"
DST_ROOT="/app/library"
# BITRATE="128k" # Use "96k" para compressão ainda maior
BITRATE="96k" # Use "96k" para compressão ainda maior

# Extrai o caminho do diretório baixado do JSON enviado pelo slskd
DIR="$(printf '%s' "${SLSKD_SCRIPT_DATA:-}" | jq -r '.localDirectoryName // empty')"
[ -n "$DIR" ] && [ -d "$DIR" ] || exit 0

find "$DIR" -type f -iname "*.flac" | while IFS= read -r file; do
  rel="${file#$SRC_ROOT/}"
  out="$DST_ROOT/${rel%.*}.opus"
  mkdir -p "$(dirname "$out")"

  # Se o .opus já existir e for válido, apenas remove o .flac residual
  if [ -s "$out" ] && ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$out" >/dev/null 2>&1; then
    rm -f "$file"
    continue
  fi

  # Converte para arquivo temporário primeiro
  if ffmpeg -nostdin -loglevel error -y -i "$file" \
    -c:a libopus -b:a "$BITRATE" -vbr on -compression_level 10 \
    -map_metadata 0 "$out.tmp.opus"; then

    # Valida se o arquivo gerado não está vazio e possui áudio legível pelo ffprobe
    if [ -s "$out.tmp.opus" ] && ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$out.tmp.opus" >/dev/null 2>&1; then
      mv "$out.tmp.opus" "$out"
      rm -f "$file"
    else
      rm -f "$out.tmp.opus"
    fi
  else
    rm -f "$out.tmp.opus"
  fi
done

# Limpa diretórios vazios dentro da pasta do download (sem nunca apagar a raiz /app/downloads)
if [ "$DIR" != "$SRC_ROOT" ]; then
  find "$DIR" -depth -type d -empty -delete
fi