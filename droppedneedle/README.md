# `DroppedNeedle` — gestão da biblioteca e pedidos (LXC Alpine `10.10.10.230`)

Segundo componente do fluxo de música self-hosted, integrado ao `slskd` na
mesma LXC `10.10.10.230` (Proxmox `soyoz`). Roda com `podman-compose`
rootless, `network_mode: host` e `userns_mode: keep-id`, expondo a UI/API em
`:8688` e acessando o `slskd` em `http://127.0.0.1:5030`.

## Topologia e armazenamento

```text
Soulseek <-> wg0 (OCI) <-> LXC 10.10.10.230
                                  ├─ slskd        :5030 / :5031 / :50300
                                  │   └─ hook FLAC -> Opus 128k VBR
                                  └─ droppedneedle :8688
                                       ├─ /mnt/transpeed1/Music/library
                                       ├─ /mnt/transpeed1/Music/downloads
                                       └─ /mnt/transpeed1/Music/share-temp
```

| Caminho no host | Caminho no container | Uso |
| --- | --- | --- |
| `droppedneedle/config` (local) | `/app/config` | `data_enc.key` (segredo; fica no rootfs da LXC) |
| `droppedneedle/cache` (local) | `/app/cache` | `library.db`, cache de metadados, capas e backups SQLite |
| `droppedneedle/plugins` (local) | `/app/plugins` | plugins instalados |
| `droppedneedle/imports` (local) | `/app/imports` | uploads pendentes de importação |
| `/mnt/transpeed1/Music` (CIFS) | `/data` | bind único com biblioteca, downloads e compartilhamento |

Regras importantes:

- Bancos SQLite e cache nunca podem ficar no CIFS; ficam nos diretórios
  locais `config/`, `cache/`, `plugins/` e `imports/` com `:Z`.
- O CIFS entra em um único bind (`/data`) sem `:Z`.
- `SLSKD_DOWNLOADS_PATH=/data/downloads` aponta para a mesma pasta que o
  `slskd` usa como `/app/downloads`.
- `slskd_incomplete_mount=/data/downloads/incomplete` acompanha o
  `directories.incomplete` do `slskd`.
- A biblioteca do DroppedNeedle é a raiz `Library` em `/data/library`.
- `x-podman: {in_pod: false}` evita o pod padrão do `podman-compose`, que
  conflita com `userns_mode: keep-id` no `podman-compose` 1.2 do LXC.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.yaml` | Serviço Podman rootless com rede host, `keep-id`, healthcheck e volumes locais/CIFS. |
| `.env.example` | Modelo de `TZ` e `MUSIC_BASE_PATH`. O `.env` real não é versionado. |
| `cache/`, `config/`, `plugins/`, `imports/` | Diretórios de runtime persistidos (conteúdo ignorado pelo git). |

## Deploy / operação no LXC

No LXC `10.10.10.230`:

```sh
cd ~/workspace/lab/services/droppedneedle

# 1. Criar .env local (TZ e MUSIC_BASE_PATH)
cp -n .env.example .env

# 2. Subir/recriar o container
podman-compose up -d

# 3. Verificar saúde e logs
podman ps
curl -s http://127.0.0.1:8688/health
podman logs -f droppedneedle
```

A imagem usada é `docker.io/droppedneedle/droppedneedle:latest`, validada
com o `slskd` `0.26.2.0`. A autenticação inicial e a configuração do cliente
de download/biblioteca são feitas pela UI em `http://10.10.10.230:8688` ou
pela API v3.

O primeiro admin foi criado no deploy; credenciais iniciais ficam apenas no
servidor em `admin-credentials.txt` (permissão `600`, não versionar). A chave
de API do `slskd` usada pelo DroppedNeedle está em
`slskd/config/slskd.yml` (`web.authentication.api_keys.droppedneedle`).

## Integração com o slskd

Configuração validada com `POST /api/v3/settings/download-client/test`:

- Cliente: `slskd` habilitado em `http://127.0.0.1:5030`
- Autenticação: `X-API-Key` com `role: readwrite` e `cidr: 127.0.0.1/32,::1/128`
- `downloads_subpath`: vazio
- `slskd_incomplete_mount`: `/data/downloads/incomplete`
- Raiz de biblioteca: `/data/library`, política `automatic`
- Script de nomes de importação: padrão com `.{ext}`, preservando `.opus`

### Limitação conhecida do fluxo FLAC → Opus

O hook `slskd/config/scripts/flac2opus.sh` converte o `.flac` baixado para
`.opus` 128k VBR e grava o resultado em `library`, apagando o `.flac` de
`downloads`. Esse fluxo funciona para downloads manuais no `slskd` e o
DroppedNeedle depois escaneia a biblioteca (ele aceita Opus no scan).

Porém, para uma solicitação feita pelo DroppedNeedle, o import espera os
arquivos em `downloads` e sua receita de qualidade automática aceita somente
FLAC/MP3; logo, o `.opus` movido para `library` pelo hook não fecha o ciclo
da solicitação. Opções a decidir:

1. Manter o hook atual e usar o `slskd` para downloads manuais, deixando o
   DroppedNeedle para biblioteca/requests apenas quando o hook não se aplicar;
2. Desabilitar a conversão síncrona no `slskd` e adotar uma conversão
   posterior na biblioteca (mais complexa, exige reescaneamento/banco do
   DroppedNeedle);
3. Adaptar o fluxo do DroppedNeedle para aceitar Opus na importação.

Enquanto a decisão não for tomada, não habilitar solicitações automáticas
no DroppedNeedle que dependam de conversão para Opus.

## Portas e rede

- `8688/tcp`: UI e API v3 do DroppedNeedle (host network; expor/mapear na
  OCI somente se necessário).
- `127.0.0.1:5030`: API do `slskd`, mesma LXC.
- `50300/tcp`: escuta Soulseek do `slskd` (DNAT na OCI para `10.10.10.230`).

## Memória e posicionamento

Medição no LXC (1 vCPU, ~1 GiB RAM + 1 GiB swap): `slskd` ~150 MB RSS e
DroppedNeedle ~140 MB RSS, ambos saudáveis. Recomendação: manter os dois no
Proxmox/LXC `10.10.10.230`; o Transpeed (`10.10.10.66`) é ARM com pouca RAM
e não deve rodar esses serviços. Se a demanda crescer, criar uma LXC/VM
separada no Proxmox com mais CPU/RAM em vez de migrar para o Transpeed.
