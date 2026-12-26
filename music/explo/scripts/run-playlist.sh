#!/bin/sh
# Janela exclusiva para rodar o Explo CLI com download pelo slskd.
#
# O DroppedNeedle e o Explo compartilham a mesma pasta downloads do slskd.
# Enquanto este wrapper executa uma playlist com download (modo normal/force):
#   1. adquire um lock exclusivo;
#   2. verifica que não há transferências ativas no slskd nem tasks ativas no DN;
#   3. pausa o container droppedneedle (nenhum auto-import/landing concorrente);
#   4. executa o Explo CLI dentro do container explo;
#   5. sempre despausa o droppedneedle no fim (inclusive em erro/sinal).
# Modo skip não baixa nada e não pausa o DN.
#
# Uso:
#   /opt/explo/run-playlist.sh --playlist weekly-exploration [--download-mode normal|skip|force]
set -eu

PLAYLIST=""
MODE="normal"
while [ $# -gt 0 ]; do
  case "$1" in
    --playlist) [ $# -ge 2 ] || { echo "falta valor para --playlist" >&2; exit 2; }; PLAYLIST="$2"; shift 2 ;;
    --download-mode) [ $# -ge 2 ] || { echo "falta valor para --download-mode" >&2; exit 2; }; MODE="$2"; shift 2 ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $1" >&2; exit 2 ;;
  esac
done
[ -n "$PLAYLIST" ] || { echo "informe --playlist <nome>" >&2; exit 2; }
case "$MODE" in normal|skip|force) ;; *) echo "download-mode inválido: $MODE" >&2; exit 2 ;; esac

LOCK=/run/lock/explo-slskd.lock
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "ERRO: já existe uma janela exclusiva do Explo em execução ($LOCK)" >&2
  exit 1
fi

# Pré-checagem: slskd sem transferências ativas e DroppedNeedle sem tasks ativas.
python3 - <<'PY'
import json, re, subprocess, sys, urllib.request, urllib.error

def parse_env(path):
    d = {}
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return d

# slskd: qualquer transferência não terminal bloqueia
env = parse_env("/opt/explo/state/.env")
url = env.get("SLSKD_URL", "").rstrip("/")
key = env.get("SLSKD_API_KEY", "")
active_slskd = []
if url and key:
    req = urllib.request.Request(url + "/api/v0/transfers/downloads", headers={"X-API-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
        for user in data or []:
            for d in user.get("directories", []):
                for f in d.get("files", []):
                    st = str(f.get("state", "")).lower()
                    done = any(x in st for x in ("completed", "failed", "errored", "cancelled", "rejected", "timedout", "aborted", "succeeded"))
                    if not done:
                        active_slskd.append(f.get("filename", "?"))
    except Exception as e:
        print(f"ERRO: não consegui consultar a fila do slskd: {e}", file=sys.stderr)
        sys.exit(3)
if active_slskd:
    print(f"ERRO: slskd com {len(active_slskd)} transferência(s) ativa(s); aguarde terminar.", file=sys.stderr)
    sys.exit(3)

# DroppedNeedle: tasks fora de estado terminal bloqueiam
try:
    cred_txt = subprocess.check_output(
        ["cat", "/opt/droppedneedle/admin-credentials.txt"], text=True
    )
except Exception as e:
    print(f"ERRO: não consegui ler credenciais do DroppedNeedle: {e}", file=sys.stderr)
    sys.exit(3)
creds = {}
for line in cred_txt.splitlines():
    for sep in (":", "="):
        if sep in line:
            k, v = line.split(sep, 1)
            creds[k.strip().lower()] = v.strip()
            break
u = creds.get("username") or creds.get("user")
p = creds.get("password") or creds.get("pass")
if not u or not p:
    print("ERRO: credenciais do DroppedNeedle ilegíveis", file=sys.stderr)
    sys.exit(3)
base = "http://127.0.0.1:8688"
def dn(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method)
    r.add_header("content-type", "application/json")
    if token:
        r.add_header("authorization", "Bearer " + token)
    with urllib.request.urlopen(r, timeout=15) as resp:
        return json.loads(resp.read() or b"{}")
try:
    tok = dn("POST", "/api/v3/auth/login", {"username": u, "password": p, "transport": "bearer"})["token"]
    tasks = dn("GET", "/api/v3/downloads/tasks?page_size=100", token=tok).get("items", [])
    # `queued` fica congelado quando o container é pausado (não gera tráfego);
    # só bloquear tarefas já em transferência/landing.
    blocking = {"downloading", "processing"}
    active_dn = [t for t in tasks if str(t.get("status", "")).lower() in blocking]
except Exception as e:
    print(f"ERRO: não consegui consultar tasks do DroppedNeedle: {e}", file=sys.stderr)
    sys.exit(3)
if active_dn:
    print(f"ERRO: DroppedNeedle com {len(active_dn)} task(s) ativa(s); aguarde terminar.", file=sys.stderr)
    sys.exit(3)
print("pré-checagem OK: fila slskd e tasks DN ociosas")
PY

PAUSED=0
cleanup() {
  if [ "$PAUSED" = "1" ]; then
    echo "despausando container droppedneedle..."
    podman unpause droppedneedle >/dev/null 2>&1 || true
    PAUSED=0
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      podman ps --format '{{.Names}}' --filter name='^droppedneedle$' | grep -q droppedneedle && break
      sleep 1
    done
  fi
}
trap cleanup EXIT INT TERM

if [ "$MODE" != "skip" ]; then
  echo "pausando droppedneedle durante a janela exclusiva do Explo..."
  podman pause droppedneedle >/dev/null
  PAUSED=1
fi

echo "executando Explo: playlist=$PLAYLIST download-mode=$MODE"
set +e
podman exec -e WEB_UI=false explo /opt/explo/explo \
  --config /opt/explo/state/.env \
  --playlist "$PLAYLIST" \
  --download-mode "$MODE" \
  --replace-playlist=false
RC=$?
set -e
echo "Explo finalizou com exit=$RC"
exit "$RC"
