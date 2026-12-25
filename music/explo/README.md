# `Explo` — descoberta de playlists no ListenBrainz + download via `slskd` (LXC 230)

O Explo complementa a stack de música com playlists personalizadas do
ListenBrainz (Weekly Exploration, Weekly Jams, Daily Jams e playlists
customizadas). Roda na **LXC Alpine `10.10.10.230`**, ao lado do `slskd` e do
Gluetun, com Podman rootless e `network_mode: host` (`:7288`). A UI é publicada
com TLS interno do Caddy em `https://explo.home.lan`.

> **Estado (2026-12-25):** adaptação e arquivos de deploy prontos no repo;
> patch Opus aplicado/testado localmente (Go 1.25, clone limpo).
> **Ainda não implantado:** a imagem ainda não foi construída/transferida
> para a LXC 230 e não há credenciais reais configuradas (ListenBrainz,
> usuário de serviço admin do Navidrome, API key própria no slskd). O primeiro
> teste deve ser um piloto **sem downloads** (`--download-mode=skip`).

O `slskd` continua com o hook global que converte `.flac/.mp3/.m4a/.wav/.ape/.wv`
para **Opus 128k VBR** e remove o original. O Explo foi adaptado para localizar
e mover esse `.opus` em vez de tentar mover o nome/extensão original anunciado
pelo Soulseek.

## Topologia

```text
ListenBrainz (recomendações)
        │
        ▼
Explo :7288 (LXC 230, Podman rootless, host net)
  ├─ /data   = /mnt/transpeed1/Music/library/explo (CIFS, sem :Z)
  ├─ /slskd  = /mnt/transpeed1/Music/downloads (CIFS, sem :Z)
  ├─ /opt/explo/state (rootfs local: .env runtime, cache, logs, capas)
  ├─ API slskd: http://10.10.10.230:5030 (Gluetun)
  └─ Subsonic/Navidrome: http://10.10.10.66:4533
                             │
slskd (Gluetun) → downloads/<pasta> → hook flac2opus.sh → .opus
                                                          │
Explo monitora a fila, aguarda o hook e move o .opus ─────┘
                                                          ▼
Navidrome (player) escaneia /mnt/hd1/Music/library (inclui explo/)
```

## Adaptação Opus (`patches/opus-migration.patch`)

Base: Explo **`v1.2.0`** (commit `51449865c526c88f05b246b4d2447efc204854d2`).
O patch versionado altera/inclui:

- `src/downloader/opus_local.go` (novo): `resolveDownloadedFile` resolve o
  nome remoto reportado pelo slskd para o arquivo local após o hook:
  - extensões convertíveis (`.flac`, `.mp3`, `.m4a`, `.wav`, `.ape`, `.wv`,
    case-insensitive) viram `<stem>.opus`;
  - se o original ainda existe **ou** há temporário oculto do hook
    (`.<name>.flac2opus.*.tmp` / `.<stem>.opus.tmp.*.opus`), retorna
    `LocalFilePending` — não marca a faixa como presente nem limpa a fila;
  - se só o `.opus` final existe, retorna `LocalFileReady` com o nome `.opus`;
  - `.opus`/`.ogg` nativos passam como estão; ausência de ambos = `LocalFileMissing`.
    O patch aceita `.opus` nativo, mas o filtro padrão de extensões não o
    inclui (com `MIN_BITRATE=256`, Opus típico de 128–192 kbps seria
    descartado); o padrão baixa FLAC/MP3/M4A/WAV/APE/WV e o hook gera Opus.
- `src/downloader/monitor.go`: no fluxo `slskd`, o monitor aguarda a conversão
  (sem `Cleanup` prematuro), respeita `SLSKD_CONVERT_TIMEOUT` (fallback para
  `SLSKD_STALL_DURATION`), só marca `track.Present=true` após `MoveDownload`
  bem-sucedido; em falha/timeout/arquivo ausente marca a faixa como skipped e
  faz cleanup, evitando playlist com faixa quebrada.
- `src/downloader/slskd.go` + `src/config/config.go`: `MoveDownload` resolve o
  arquivo local antes de copiar/mover e atualiza `track.File` para `.opus`
  (inclusive com `PATH_TEMPLATE`); novo `SLSKD_CONVERT_TIMEOUT` (minutos,
  padrão `15`).
- `src/downloader/opus_local_test.go` (novo): testes unitários da resolução
  (pending/ready/missing, temporários ocultos, extensões, Unicode), da
  preferência por `.opus` no `MoveDownload`/path template e do monitor
  (espera conversão, timeout, falha de move sem marcar `Present`).
- `sample.env` e `src/web/sample.env`: documentam `SLSKD_CONVERT_TIMEOUT`.

Validação local (desktop, Go 1.25 em container):

```sh
podman run --rm --network host -v /caminho/explo-src:/src -w /src \
  docker.io/library/golang:1.25-alpine go test ./src/downloader/...
# ok explo/src/downloader
```

> O `Dockerfile` upstream usa tags móveis (`node:20-alpine`,
> `golang:1.25-alpine`, `python:3.12-alpine`) e o `docker/start.sh` executa
> `pip install --upgrade yt-dlp` no boot e agenda atualização por cron. A
> imagem local é fixada na release `1.2.0-opus`, mas o `yt-dlp` pode mudar
> sem rebuild; o stack está configurado só com `slskd` (sem YouTube). Se
> YouTube for habilitado no futuro, validar o `yt-dlp` antes e considerar
> fixar dependências/desabilitar o update automático.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.yaml` | Serviço Podman rootless (`in_pod: false`, host net, `:7288`), estado local `./state`, binds CIFS `library/explo` e `downloads` sem `:Z`, healthcheck Python, UI autenticada. |
| `.env.example` | Modelo do `.env` do Compose (`TZ`, `MUSIC_BASE_PATH`, `EXPLO_UI_USERNAME`/`EXPLO_UI_PASSWORD`). Segredos reais só na LXC. |
| `explo.env.example` | Modelo do `.env` de runtime em `./state/.env` (ListenBrainz, Subsonic/Navidrome, slskd, extensões/timeout). Sem tokens/senhas reais. |
| `build.sh` | Clone raso no desktop no commit da `v1.2.0`, aplica o patch e faz `podman build` da imagem `localhost/explo:1.2.0-opus`; `--save` gera tar para transferir. |
| `patches/opus-migration.patch` | Patch contra o Explo `v1.2.0` (resolução `.opus`, espera/timeout, cleanup seguro, testes). |
| `state/` | Runtime local da LXC (`.env`, `data/`, cache, logs). Conteúdo ignorado pelo git; só `.gitkeep` versionado. |

## Pré-requisitos antes de habilitar downloads

1. **Build no desktop** (não compilar na LXC 230, 1 vCPU). Fora de `/tmp`
   (tmpfs volátil); `BUILD_DIR` padrão `~/explo-build`:

   ```sh
   cd music/explo
   ./build.sh --save
   # gera localhost/explo:1.2.0-opus e ~/explo-build/explo-1.2.0-opus.tar
   scp ~/explo-build/explo-1.2.0-opus.tar juca@10.10.10.230:/tmp/
   ```

   Na LXC `10.10.10.230`:

   ```sh
   podman load -i /tmp/explo-1.2.0-opus.tar
   podman images | grep explo
   rm -f /tmp/explo-1.2.0-opus.tar
   ```

2. **Diretórios e envs na LXC** (nunca versionar valores reais):

   ```sh
   cd ~/workspace/lab/services/music/explo
   mkdir -p state /mnt/transpeed1/Music/library/explo
   cp -n .env.example .env
   cp -n explo.env.example state/.env
   chmod 600 .env state/.env
   chmod 700 state
   $EDITOR .env state/.env      # credenciais/UI/tokens ficam só aqui
   ```

   - No `.env` do Compose: defina `EXPLO_UI_USERNAME` e
     `EXPLO_UI_PASSWORD` fortes e únicos. A UI **não** deve ficar sem login.
   - No `state/.env`: `LISTENBRAINZ_USER`/`LISTENBRAINZ_USER_TOKEN`, usuário
     de serviço do Navidrome (`EXPLO_SYSTEM=subsonic`,
     `SYSTEM_URL=http://10.10.10.66:4533`), API key do slskd.
   - **Navidrome:** criar um usuário de serviço dedicado (ex.: `explo`) com
     senha própria e **privilégio de administrador** no Navidrome. O Explo
     chama `startScan` antes de montar a playlist e o Navidrome só aceita
     esse endpoint para admins; usar a conta `explo` em
     `SYSTEM_USERNAME`/`SYSTEM_PASSWORD` (senha só em `state/.env`) evita
     guardar a senha do admin pessoal. Alternativa: usuário comum em
     `SYSTEM_USERNAME` + conta admin separada em
     `ADMIN_SYSTEM_USERNAME`/`ADMIN_SYSTEM_PASSWORD`. Não reutilizar a senha
     do admin pessoal em `SYSTEM_PASSWORD`.
   - **ListenBrainz:** confirmar que os scrobbles estão chegando ao perfil
     antes de avaliar recomendações; o token fica só em `state/.env`.

3. **API key própria do Explo no `slskd`** (não reutilizar a do
   DroppedNeedle). No `music/slskd/config/slskd.yml` **real, somente na LXC
   230**, adicionar em `web.authentication.api_keys` uma chave `explo` com
   `role: readwrite` e chave aleatória longa (ex.: `openssl rand -hex 32`),
   sem imprimir o valor em logs/docs. O modelo em
   [`../slskd/config/slskd.yml.example`](../slskd/config/slskd.yml.example)
   traz o exemplo sem segredo. O CIDR deve cobrir a origem real das chamadas
   do Explo (host net na própria LXC / porta publicada pelo Gluetun):
   começar com `127.0.0.1/32,::1/128,10.10.10.230/32,10.89.0.0/24`, validar
   nos logs/teste e restringir ao mínimo possível. Depois recriar o `slskd`
   (o `slskd` lê a config no start) e testar a API sem deixar a chave em
   histórico/log. Copiar o valor para `SLSKD_API_KEY` em `state/.env`.

4. **Conflito com o DroppedNeedle:** o DroppedNeedle na `player` também está
   configurado para ler `downloads` do `slskd` e importar automaticamente.
   Antes de habilitar downloads do Explo, confirmar que os dois não vão
   consumir/mover o mesmo `.opus` ao mesmo tempo (o Explo move o arquivo de
   `/slskd` para `/data`; o DN também pode tentar importá-lo). Se o DN ainda
   estiver com importação automática ativa para o mesmo `slskd`, isolar o
   fluxo (desabilitar a importação automática do DN para downloads do Explo
   ou usar outro destino/instância) e validar com uma única faixa de teste.
   Não habilitar `SLSKD_MIGRATE_DOWNLOADS=true` na library de produção antes
   desse teste.

5. **Caddy (gateway `10.10.10.27`):** o bloco `explo.home.lan` está no
   `caddy/Caddyfile` do repo; aplicar somente depois de o container estar de
   pé e validar `https://explo.home.lan`. CrowdSec não substitui o login da
   UI; não expor `:7288` para a Internet.

## Deploy / operação na LXC 230

```sh
cd ~/workspace/lab/services/music/explo

# 1. Subir (imagem local já carregada)
podman-compose up -d

# 2. Saúde/porta/logs (sem imprimir segredos)
podman ps --filter name=explo
podman healthcheck run explo
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7288/api/ui/setup-status
podman logs --tail 50 explo
```

- Autenticação: a UI deve responder login em `https://explo.home.lan` ou
  `http://10.10.10.230:7288`; confirme que `/api/ui/config` sem sessão não
  devolve a configuração.
- **Piloto sem download** (recomendado primeiro): pela UI, rodar manualmente
  `weekly-exploration` com `download-mode=skip`; confirmar que o Explo
  consulta o Navidrome, cria a playlist e só usa faixas já existentes. Ou,
  dentro do container (não imprime segredos):

  ```sh
  podman exec explo ./explo --config /opt/explo/state/.env \
    --playlist weekly-exploration --download-mode=skip
  ```

- **Teste de aquisição com uma única faixa** (só depois do piloto e de
  resolver o conflito com o DroppedNeedle): usar uma playlist customizada
  pequena, observar nos logs do Explo o estado `waiting for Opus conversion`,
  confirmar via `ffprobe` que o arquivo em `library/explo` é Opus e que não
  sobrou FLAC/temporário oculto em `downloads`; depois conferir rescan e
  playlist no Navidrome. Só então habilitar agendamento semanal na UI.
- **Permissões CIFS:** `SLSKD_KEEP_PERMISSIONS=false` no runtime evita
  `chmod` na cópia para o CIFS; se a cópia/remoção falhar, validar escrita e
  remoção como o usuário do container (`root` rootless = `juca` no host) e
  não usar `:Z` nos binds CIFS. Estado (`state/`) sempre no rootfs local.
- **Healthcheck/autostart na LXC 230:** seguir o padrão do stack já
  implantado (`/etc/local.d/music-stack.start` e cron de
  `podman healthcheck run ...`), incluindo `explo` depois de validado.

## Diagnóstico e rollback

- Logs: `podman logs -f explo` (o volume local também grava logs em
  `state/data/logs/explo.log`).
- `podman exec explo ./explo --version` deve mostrar a versão
  `v1.2.0-opus` (build arg).
- Se o hook não rodar/falhar, o Explo aguarda até `SLSKD_CONVERT_TIMEOUT`
  (padrão 15 min), marca a faixa como skipped e faz cleanup no slskd; o
  arquivo original restaurado pode ficar em `downloads` para inspeção manual.
- Rollback de imagem/config: parar o serviço (`podman-compose down`), manter
  `state/` e `library/explo` preservados (não apagar dados sem pedido do
  usuário). Não há migração de banco do Navidrome envolvida.
- Nunca colar `.env`, `state/.env`, API keys, tokens ou cookies em issues,
  logs, docs, prompts ou commits.
