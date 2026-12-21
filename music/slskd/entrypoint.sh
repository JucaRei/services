#!/bin/sh
set -eu

# Os binds do compose ocultam os diretórios criados na imagem; o slskd exige
# que os diretórios configurados (incomplete, share-temp, library) existam.
mkdir -p \
  /app/config \
  /app/data \
  /app/downloads \
  /app/downloads/incomplete \
  /app/share-temp \
  /app/library

exec ./slskd "$@"
