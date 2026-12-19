# `slskd` — Cliente Soulseek self-hosted (LXC Alpine `10.10.10.230`)

Componente de download do fluxo de música self-hosted: o `slskd` roda no LXC
`10.10.10.230` (Proxmox `soyoz`), com Podman rootless, e sai para a rede
Soulseek exclusivamente pelo túnel WireGuard da OCI (`155.181.176.184`).
Depois do download, um hook nativo (`DownloadDirectoryComplete`) converte os
`.flac` para `.opus` (128k VBR) e entrega a biblioteca em
`/mnt/transpeed1/Music/library`, de onde Navidrome e Jellyfin fazem o scan.

> Equivalente, neste homelab, ao bloco `slskd + Gluetun` do fluxo de
> referência (DroppedNeedle / sonic-bridge / Navidrome / Jellyfin): o
> isolamento de rede é feito pelo túnel WireGuard do gateway OCI em vez do
> Gluetun. Futuramente, DroppedNeedle ou sonic-bridge podem usar a API web do
> `slskd` (`:5030`) e a pasta `library` como backend.

---

## Topologia

- **LXC:** Alpine unprivileged `10.10.10.230`, usuário `juca` (UID `1000`).
- **Podman rootless:** driver `vfs`, `BUILDAH_ISOLATION=chroot`; `/run/user/1000` persistido via OpenRC.
- **Rede:** tráfego roteado pela `wg0` do gateway OCI (`10.10.10.23`). Na
  OCI, `DNAT` das portas TCP `50300` e `50301` para `10.10.10.230`. Interface
  web em `:5030`.
- **Armazenamento:** `/mnt/transpeed1/Music` (atenção: `Music`, **sem `s`**).
  O diretório é montado via CIFS/Samba no Proxmox `soyoz`
  (`uid=101000,gid=101000`) e repassado ao LXC via bind mount (`mp0`).
  - Volumes do Transpeed (`downloads`, `share-temp`, `library`) **não** usam `:Z`.
  - Apenas os diretórios locais (`./config`, `./data`) usam `:Z`.

```text
Soulseek <-> wg0 (OCI) <-> LXC 10.10.10.230:50300/50301
                                  │
                                  ├─ web/API :5030
                                  ├─ /mnt/transpeed1/Music/downloads
                                  ├─ /mnt/transpeed1/Music/share-temp
                                  └─ /mnt/transpeed1/Music/library
                                               │
                                     hook flac2opus.sh
                                     (FLAC -> Opus 128k VBR)
                                               │
                                     Navidrome / Jellyfin
```

---

## Arquivos

| Arquivo | Função |
| --- | --- |
| `Containerfile` | Imagem Alpine multi-stage: baixa o release oficial `linux-musl` do `slskd` (`SLSKD_VERSION`, `SLSKD_ARCH`) — a imagem oficial `slskd/slskd` usa binário glibc cujo SQLite exige `fcntl64`, ausente no `gcompat` do Alpine — e instala `ffmpeg`, `jq`, `libgcc`, `libstdc++`, `tini` e `tzdata`. Define `SLSKD_APP_DIR=/app` e os demais `ENV`. |
| `entrypoint.sh` | Cria os diretórios dos binds (que ocultam os da imagem) antes de executar `./slskd`. |
| `docker-compose.yaml` | Orquestração Podman rootless, portas, volumes, healthcheck e `SLSKD_CONFIG=/app/config/slskd.yml`. |
| `.env.example` | Modelo de `.env` (credenciais e `MUSIC_BASE_PATH`). |
| `config/slskd.yml.example` | Configuração no schema atual (`integrations` e `transfers.upload`), **sem** interpolação de variáveis. |
| `config/scripts/flac2opus.sh` | Hook de pós-download: converte `.flac` → `.opus` 128k VBR, valida com `ffprobe`, apaga o `.flac` só após sucesso e remove diretórios vazios. |

### Credenciais

O `slskd` **não substitui `${VAR}` dentro do YAML**. As credenciais são
passadas pelo `.env` diretamente com os nomes de ambiente que o `slskd` lê:

| Variável | Uso |
| --- | --- |
| `SLSKD_SLSK_USERNAME` / `SLSKD_SLSK_PASSWORD` | Conta Soulseek |
| `SLSKD_USERNAME` / `SLSKD_PASSWORD` | Login da Web UI / API |
| `MUSIC_BASE_PATH` | Base dos binds do Transpeed (padrão `/mnt/transpeed1/Music`) |

---

## Deploy / Atualização no LXC

No LXC `10.10.10.230`:

```sh
cd ~/workspace/services/slskd

# 1. Criar .env e slskd.yml na primeira vez (ou ajustar os existentes)
cp -n .env.example .env
cp -n config/slskd.yml.example config/slskd.yml
$EDITOR .env config/slskd.yml

# 2. Garantir diretórios locais e binds do Transpeed
mkdir -p data \
  /mnt/transpeed1/Music/downloads/incomplete \
  /mnt/transpeed1/Music/share-temp \
  /mnt/transpeed1/Music/library

# 3. Garantir permissão de execução do hook
chmod +x config/scripts/flac2opus.sh

# 4. Subir/recompilar
podman-compose up -d --build
# (ou: podman compose up -d --build)

# 5. Verificar
podman ps
podman logs -f slskd
curl -s http://127.0.0.1:5030/health
```

Ao atualizar uma instalação existente, confira:

1. `slskd.yml` usa `integrations:` (plural) e `transfers.upload` (não
   `integration:` nem `limits:`), conforme o schema atual do `slskd`.
2. `slskd.yml` não contém `${SLSKD_USERNAME}` e afins; as credenciais estão
   no `.env` com os nomes `SLSKD_SLSK_*` / `SLSKD_*`.
3. `.env` aponta `MUSIC_BASE_PATH=/mnt/transpeed1/Music`.
4. O compose sobe com `SLSKD_CONFIG=/app/config/slskd.yml`; sem isso o
   `slskd` procuraria o YAML em outro caminho (por exemplo `/app/slskd.yml`).

Para atualizar a versão do binário, ajuste `ARG SLSKD_VERSION` no
`Containerfile` (ou passe `--build-arg SLSKD_VERSION=<tag>`); em hosts ARM,
ajuste também `SLSKD_ARCH` (`arm64` ou `arm`).

---

## Funcionamento do hook `flac2opus.sh`

Disparado pelo evento `DownloadDirectoryComplete`:

1. Lê `localDirectoryName` de `SLSKD_SCRIPT_DATA` via `jq` e valida que o
   caminho está dentro de `/app/downloads`.
2. Converte cada `.flac` para `${out}.tmp.$$.opus` com:
   `libopus`, `128k` VBR, `compression_level 10`, preservando metadados.
3. Valida o temporário com `ffprobe` (codec `opus`, duração > 0 e arquivo não
   vazio). Só então faz `mv` atômico para `library/.../*.opus` e remove o
   `.flac` original.
4. Se o `.opus` final já existir e for um Opus válido, apenas remove o `.flac`
   residual (idempotência).
5. Remove diretórios vazios resultantes dentro da pasta baixada.
6. Em caso de falha, mantém o `.flac` e descarta o temporário.

Bitrate configurável pelo ambiente do container, por exemplo
`OPUS_BITRATE=96k`; o padrão é `128k`.

---

## Troubleshooting

- **Configuração não carregada / credenciais literais:** verifique se
  `SLSKD_CONFIG=/app/config/slskd.yml` aparece em `podman inspect slskd` e se
  `slskd.yml` não tem placeholders `${...}`.
- **Erro de validação no YAML:** use `integrations` (plural) e
  `transfers.upload`. Chaves antigas (`integration`, `limits`, `global`,
  `groups`) causam erro ou são ignoradas nas versões atuais.
- **Hook não executa:** confira os logs do container e se o caminho
  `/app/config/scripts/flac2opus.sh` existe dentro do container
  (`podman exec slskd ls -l /app/config/scripts/`).
- **Falha de escrita no CIFS:** confirme o dono `101000:101000` no Proxmox e
  o mapeamento de UID do LXC/Podman rootless; não use `:Z` nesses binds.
- **Porta Soulseek:** a `50300` é a porta de escuta; garanta que o DNAT na OCI
  aponte para `10.10.10.230` e que o tráfego do LXC saia pela `wg0`.
