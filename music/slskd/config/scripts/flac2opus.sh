#!/bin/sh
set -eu

SRC_ROOT="/app/downloads"
# Qualidade máxima: Opus a 256k VBR (alvo; o VBR gasta bits só onde a
# música pede), esforço máximo de compressão (10) com aplicação de áudio.
# O hook converte APENAS fontes lossless (.flac/.wav/.ape/.wv e .m4a
# SOMENTE quando o ffprobe confirma codec_name == alac); .mp3 e .m4a AAC
# ficam intactos (nada de transcodificação lossy→lossy). `OPUS_BITRATE`
# permite ajustar o alvo (ex.: 192k) sem editar o script.
BITRATE="${OPUS_BITRATE:-256k}"

# Extrai o diretório baixado do JSON enviado pelo slskd no evento
# DownloadDirectoryComplete. Trate o conteúdo como dado não confiável.
DIR="$(printf '%s' "${SLSKD_SCRIPT_DATA:-}" | jq -r '.localDirectoryName // empty' 2>/dev/null || true)"

# Só processa caminhos dentro da árvore de downloads.
case "$DIR" in
  "$SRC_ROOT"/*) ;;
  *) exit 0 ;;
esac
[ -d "$SRC_ROOT" ] && [ -d "$DIR" ] || exit 0

# Normaliza o caminho (inclusive `..` e links) e confirma que continua dentro
# de /app/downloads.
REAL_SRC="$(cd "$SRC_ROOT" && pwd -P)"
REAL_DIR="$(cd "$DIR" && pwd -P)" || exit 0
case "$REAL_DIR" in
  "$REAL_SRC"/*) ;;
  *) exit 0 ;;
esac
[ "$REAL_DIR" != "$REAL_SRC" ] || exit 0

LIST_FILE="$(mktemp /tmp/flac2opus.XXXXXX)"
TMP_FILE=""
HIDDEN_FILE=""
ORIG_FILE=""

cleanup() {
  rm -f "$LIST_FILE"
  [ -z "$TMP_FILE" ] || rm -f "$TMP_FILE"
  if [ -n "$HIDDEN_FILE" ] && [ -n "$ORIG_FILE" ] && [ -e "$HIDDEN_FILE" ]; then
    mv "$HIDDEN_FILE" "$ORIG_FILE" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

is_valid_opus() {
  [ -s "$1" ] || return 1

  codec="$(ffprobe -v error -select_streams a:0 \
    -show_entries stream=codec_name -of default=noprint_wrappers=1:nokey=1 \
    "$1" 2>/dev/null || true)"
  [ "$codec" = "opus" ] || return 1

  duration="$(ffprobe -v error \
    -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 \
    "$1" 2>/dev/null || true)"
  [ -n "$duration" ] && [ "$duration" != "N/A" ] || return 1
  awk -v d="$duration" 'BEGIN { exit !(d > 0) }'
}

# Só fontes lossless viram Opus. MP3 e M4A/AAC passam intactos (sem perda
# de geração lossy→lossy); M4A só entra quando o ffprobe confirma ALAC.
is_lossless_source() {
  _file="$1"
  _name="${_file##*/}"
  _ext="${_name##*.}"
  _ext="$(printf '%s' "$_ext" | tr '[:upper:]' '[:lower:]')"
  case "$_ext" in
    flac|wav|ape|wv) return 0 ;;
    m4a)
      _codec="$(ffprobe -v error -select_streams a:0 \
        -show_entries stream=codec_name -of default=noprint_wrappers=1:nokey=1 \
        "$_file" 2>/dev/null || true)"
      [ "$_codec" = "alac" ] || return 1
      return 0 ;;
    *) return 1 ;;
  esac
}

# Candidatos lossless: FLAC, WAV, APE, WV e M4A (ALAC confirmado no loop).
find "$REAL_DIR" -type f \( \
    -iname '*.flac' -o -iname '*.wav' -o -iname '*.ape' \
    -o -iname '*.wv' -o -iname '*.m4a' \
  \) > "$LIST_FILE"

# Remove chaves de comentário que o DroppedNeedle recusa ao regravar tags
# Vorbis: válidas são bytes 0x20-0x7D exceto '=' (ex.: a chave "❤" que
# M4As de origem iTunes trazem). Best-effort: se o remux falhar, mantém o
# arquivo como está (a validação seguinte ainda protege o original).
sanitize_metadata() {
  _file="$1"
  _keys="$(mktemp /tmp/flac2opus-keys.XXXXXX)"
  ffprobe -v error -select_streams a:0 -show_entries stream_tags \
    -of json "$_file" 2>/dev/null \
    | jq -r '.streams[0].tags // {} | keys[] | select((test("^[ -}]+$") | not) or contains("="))' \
    > "$_keys" 2>/dev/null || true
  [ -s "$_keys" ] || { rm -f "$_keys"; return 0; }
  while IFS= read -r _key; do
    [ -n "$_key" ] || continue
    _tmp2="${_file}.clean.$$.opus"
    if ffmpeg -nostdin -loglevel error -y -i "$_file" -map 0:a:0 -c:a copy \
        -f opus -map_metadata 0 -metadata:s:a "$_key"="" "$_tmp2" 2>/dev/null; then
      mv -f "$_tmp2" "$_file"
    else
      rm -f "$_tmp2"
    fi
  done < "$_keys"
  rm -f "$_keys"
  return 0
}

while IFS= read -r file; do
  name="${file##*/}"
  # Nunca processa arquivos ocultos (temporários de execuções anteriores).
  case "$name" in
    .*) continue ;;
  esac

  dir="${file%/*}"
  # Deixa .mp3 e .m4a AAC (e qualquer outra fonte lossy) intactos.
  is_lossless_source "$file" || continue

  # Stem é tudo antes da ÚLTIMA extensão (nomes têm pontos: "01. Track.flac").
  stem="${name%.*}"
  out="${dir}/${stem}.opus"

  # Se o .opus já existir e for um Opus válido, apenas remove o arquivo
  # original residual (idempotência em reexecuções do evento).
  if is_valid_opus "$out"; then
    rm -f "$file"
    continue
  fi

  # Esconde o arquivo de entrada antes de converter: o DroppedNeedle ignora
  # arquivos ocultos e não pode importar um arquivo em conversão.
  hidden="${dir}/.${name}.flac2opus.$$.tmp"
  if ! mv "$file" "$hidden"; then
    continue
  fi
  ORIG_FILE="$file"
  HIDDEN_FILE="$hidden"

  # Converte para um temporário oculto no mesmo diretório (mv atômico).
  TMP_FILE="${dir}/.${stem}.opus.tmp.$$.opus"
  rm -f "$TMP_FILE"
  if ffmpeg -nostdin -loglevel error -y -i "$hidden" \
      -map 0:a:0 -af "aresample=48000:resampler=soxr:precision=28" \
      -c:a libopus -b:a "$BITRATE" -vbr on -compression_level 10 \
      -application audio \
      -map_metadata 0 "$TMP_FILE" \
    && sanitize_metadata "$TMP_FILE" \
    && is_valid_opus "$TMP_FILE"; then
    # Só substitui o destino e apaga o original após validar o temporário.
    mv -f "$TMP_FILE" "$out"
    TMP_FILE=""
    rm -f "$hidden"
    HIDDEN_FILE=""
    ORIG_FILE=""
  else
    rm -f "$TMP_FILE"
    TMP_FILE=""
    # Restaura o arquivo original para nova tentativa futura.
    mv "$hidden" "$file" 2>/dev/null || true
    if [ -e "$hidden" ]; then
      HIDDEN_FILE="$hidden"
    else
      HIDDEN_FILE=""
      ORIG_FILE=""
    fi
  fi
done < "$LIST_FILE"

# Limpa diretórios vazios dentro da pasta do download (sem apagar a raiz
# /app/downloads). Se o diretório baixado ficar vazio, ele também é removido.
if [ "$REAL_DIR" != "$REAL_SRC" ]; then
  find "$REAL_DIR" -depth -type d -empty -delete
fi
