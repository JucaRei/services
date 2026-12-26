# `slskd` — Cliente Soulseek self-hosted (LXC Alpine `10.10.10.230`)

Componente de download do fluxo de música self-hosted: o `slskd` roda no LXC
`10.10.10.230` (Proxmox `soyoz`), com Podman rootless, e sai para a rede
Soulseek exclusivamente pelo túnel WireGuard do **Gluetun** (peer dedicado
`10.66.66.7/32` na `wg0` da OCI `155.181.176.184`).
Depois do download, um hook nativo (`DownloadDirectoryComplete`) converte os
formatos **lossless** baixados (`.flac`, `.wav`, `.ape`, `.wv` e `.m4a`
somente quando o `ffprobe` confirma ALAC) para `.opus` **256k VBR** (SoX
resample 48 kHz, `-application audio`, `compression_level 10`) no mesmo
diretório de `downloads`; `.mp3` e `.m4a` AAC ficam intactos (sem
transcodificação lossy→lossy). O DroppedNeedle importa e tagueia o `.opus`
em `/mnt/transpeed1/Music/library`, que o Navidrome escaneia p/ streaming de
música. O **Explo** (`../explo/`) é um segundo consumidor opcional da API do
slskd: aguarda o hook gerar o `.opus` e move a faixa para `library/explo`
(o Navidrome também escaneia essa subpasta). O
Jellyfin desta casa é **só p/ vídeos** (NanoPi/gateway, shares de
filmes/séries/animes) — não escaneia a library de música.

> Implementa o bloco `slskd + Gluetun` do diagrama de referência: o
> `Gluetun` roda ao lado do `slskd` na LXC 230, e o `slskd` compartilha o
> namespace de rede dele (`network_mode: service:gluetun`) — o kill switch e
> a rota WireGuard são do Gluetun. O DroppedNeedle (na LXC `player`,
> `10.10.10.66`) consome a API do slskd em `http://10.10.10.230:5030`, usando
> a pasta `library` como raiz gerenciada. Veja `../droppedneedle/README.md`.
>
> O fluxo FLAC → Opus é aceito na importação automática do DroppedNeedle
> (patch `../droppedneedle/patches/opus-import.patch`): o `.opus` fica em
> `downloads` e é importado para `library` sem conversão posterior para
> `.m4a`. O Explo tem patch próprio (`../explo/patches/opus-migration.patch`)
> para esperar o hook e mover o `.opus`; **não** deixe DroppedNeedle e Explo
> disputando a mesma fila de downloads ao mesmo tempo (ver
> `../explo/README.md`).

---

## Topologia

- **LXC:** Alpine unprivileged `10.10.10.230`, usuário `juca` (UID `1000`).
- **Podman rootless:** driver `overlay` com `mount_program =
  /usr/bin/fuse-overlayfs` (migrado de `vfs` em 2026-12-25/26;
  `/home/juca/.local/share/containers/storage` caiu de ~13,4 GB para ~1,1 GB
  e o `/` do CT de ~14,1 GB/38% para ~1,8 GB/5%), `BUILDAH_ISOLATION=chroot`;
  `/run/user/1000` persistido via OpenRC.
- **Rede:** `gluetun` e `slskd` sobem no projeto `slskd` (rede bridge
  `slskd_default`, `10.89.0.0/24`). O `gluetun` cria `tun0` (`10.66.66.7/32`)
  e mantém firewall default DROP (kill switch); o `slskd` compartilha esse
  netns. O tráfego externo do túnel sai pela rota padrão da LXC (desde
  2026-12-26 gateway `10.10.10.1`, WAN residencial TIM; antes era
  `10.10.10.23`) até o endpoint público da OCI, onde o peer `10.66.66.7/32`
  está autorizado na `wg0`. O `downtify` também usa a rota padrão e agora sai
  pela WAN residencial, enquanto o `slskd` continua saindo **só** pelo IP da
  OCI (`155.181.176.184`).
- **Portas:** `5030/5031` (web/API) são publicadas pelo Gluetun na LXC
  (`FIREWALL_INPUT_PORTS=5030,5031`). `50300/50301` (Soulseek) não são
  publicadas na LXC: a OCI faz `DNAT` direto para `10.66.66.7` (entrada via
  `tun0`, liberada por `FIREWALL_VPN_INPUT_PORTS=50300,50301`).
- **Armazenamento:** `/mnt/transpeed1/Music` (atenção: `Music`, **sem `s`**).
  O diretório é montado via CIFS/Samba no Proxmox `soyoz`
  (`uid=101000,gid=101000`) e repassado ao LXC via bind mount (`mp0`).
  - Volumes do Transpeed (`downloads`, `share-temp`, `library`) **não** usam `:Z`.
  - Apenas os diretórios locais (`./config`, `./data`) usam `:Z`.

```text
Soulseek (50300/50301)
    ▲   │
    │   ▼  DNAT OCI:50300-50301 -> 10.66.66.7 (tun0)
wg0 OCI (peer 10.66.66.7/32) ◄── Gluetun (netns compartilhado com slskd)
    │                              LXC 10.10.10.230
    │                              ├─ 5030/5031 web/API (publicadas na LXC)
    │                              ├─ TUN: /dev/net/tun concedido no CT 230
    │                              ├─ /mnt/transpeed1/Music/downloads
    │                              │       └─ hook flac2opus.sh (lossless -> Opus 256k VBR; MP3/AAC intactos)
    │                              ├─ /mnt/transpeed1/Music/share-temp
    │                              └─ /mnt/transpeed1/Music/library
    │                                           ▲
    └─ retorno do túnel pela rota padrão      DroppedNeedle (LXC player 10.10.10.66)
       da LXC via 10.10.10.1 (WAN TIM)          importa .opus / tagueia
                                                        │
                                                Navidrome (música)
                                                        Jellyfin: só vídeos, outra stack
```

---

## Arquivos

| Arquivo | Função |
| --- | --- |
| `Containerfile` | Imagem Alpine multi-stage: baixa o release oficial `linux-musl` do `slskd` (`SLSKD_VERSION`, `SLSKD_ARCH`) — a imagem oficial `slskd/slskd` usa binário glibc cujo SQLite exige `fcntl64`, ausente no `gcompat` do Alpine — e instala `ffmpeg`, `jq`, `libgcc`, `libstdc++`, `tini` e `tzdata`. Define `SLSKD_APP_DIR=/app` e os demais `ENV`. |
| `entrypoint.sh` | Cria os diretórios dos binds (que ocultam os da imagem) antes de executar `./slskd`. |
| `docker-compose.yaml` | Orquestração Podman rootless: serviço `gluetun` (kill switch WireGuard, portas `5030/5031`, firewall) + `slskd` com `network_mode: service:gluetun` (env explícito, sem a chave WireGuard), volumes, healthchecks e `SLSKD_CONFIG=/app/config/slskd.yml`. |
| `.env.example` | Modelo de `.env` (credenciais do slskd, `MUSIC_BASE_PATH` e variáveis do Gluetun/WireGuard, sem chaves reais). |
| `config/slskd.yml.example` | Configuração no schema atual (`integrations`, `transfers.upload` e `web.authentication.api_keys`), **sem** interpolação de variáveis; o CIDR de exemplo já cobre o IP do Gluetun na rede podman. |
| `config/scripts/flac2opus.sh` | Hook de pós-download: converte **apenas fontes lossless** (`.flac`, `.wav`, `.ape`, `.wv`, e `.m4a` só se `ffprobe` confirmar `alac`) → `.opus` **256k VBR** (SoX 48 kHz, `compression_level 10`, `-application audio`) no mesmo diretório de `downloads`, valida com `ffprobe`, troca de forma atômica, apaga o original só após sucesso, restaura em falha e remove diretórios vazios; `.mp3` e `.m4a` AAC ficam intactos; `.opus/.ogg` nativos passam como estão. |

### Credenciais

O `slskd` **não substitui `${VAR}` dentro do YAML**. As credenciais são
passadas pelo `.env` diretamente com os nomes de ambiente que o `slskd` lê:

| Variável | Uso |
| --- | --- |
| `SLSKD_SLSK_USERNAME` / `SLSKD_SLSK_PASSWORD` | Conta Soulseek |
| `SLSKD_USERNAME` / `SLSKD_PASSWORD` | Login da Web UI / API |
| `MUSIC_BASE_PATH` | Base dos binds do Transpeed (padrão `/mnt/transpeed1/Music`) |

As chaves de API ficam em `config/slskd.yml`
(`web.authentication.api_keys.<cliente>.key`), porque o `slskd` também não
interpola ambiente nessa parte do YAML. Use **uma chave por cliente** para
revogação/atribuição independentes; elas não são versionadas e o
`slskd.yml.example` traz apenas placeholders:

- `droppedneedle`: usada pelo DroppedNeedle na LXC `player` (`10.10.10.66`),
  que acessa `http://10.10.10.230:5030`. `cidr`:
  `127.0.0.1/32,::1/128,10.10.10.66/32,10.89.0.0/24`.
- `explo` (**ativa** desde 2026-12-25): usada pelo Explo na LXC `player`
  (`10.10.10.66`/`10.0.3.179`), que chama `http://10.10.10.230:5030`;
  `cidr`:
  `127.0.0.1/32,::1/128,10.10.10.230/32,10.10.10.66/32,10.0.3.179/32,10.89.0.0/24`.
  Nunca reutilize a chave do DroppedNeedle.

Com o slskd no netns do Gluetun, chamadas à porta publicada `5030` chegam com
origem na rede `10.89.0.0/24` (eth0 do Gluetun; o IP pode variar a cada
recriação, ex.: `10.89.0.3`, `10.89.0.5`); por isso o `cidr` real inclui
`10.89.0.0/24` além dos IPs diretos `127.0.0.1` e dos clientes.

Os segredos do Gluetun (`WIREGUARD_PRIVATE_KEY`, chaves, etc.) ficam **só**
no `.env` da LXC (modo `600`). O compose repassa essas variáveis apenas ao
container `gluetun`; o `slskd` **não** usa `env_file`, recebendo somente
credenciais do slskd, `TZ` e `MUSIC_BASE_PATH`.

---

## Deploy / Atualização no LXC

No LXC `10.10.10.230`:

```sh
cd ~/workspace/lab/services/music/slskd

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

# 4. Compilar a imagem (isolation chroot é obrigatório no Podman rootless
#    dentro desta LXC) e subir o stack Gluetun + slskd
podman build --isolation chroot --network host \
  -t localhost/slskd-ffmpeg:latest -f Containerfile .
# Com userns_mode: keep-id, config/ e data/ devem pertencer a juca:juca
# (1000:1000 real do host); NÃO use `podman unshare chown -R` neles.
podman-compose up -d
podman logs --tail 25 gluetun
podman logs --tail 25 slskd

# 5. Verificar
podman ps
podman healthcheck run gluetun slskd
curl -s http://127.0.0.1:5030/health
curl -s http://10.10.10.230:5030/health
podman exec gluetun cat /tmp/gluetun/ip   # deve ser o IP público da OCI
```

O compose usa **Gluetun ativo** (`network_mode: service:gluetun` no slskd):

- `5030` (HTTP/Web UI) e `5031` (HTTPS self-signed) são publicadas no host
  da LXC pelo Gluetun (`FIREWALL_INPUT_PORTS`) via `rootlessport`.
- `50300` (Soulseek) e `50301` **não** são publicadas na LXC; a OCI faz
  `DNAT` direto para `10.66.66.7` (entrada em `tun0`, liberada por
  `FIREWALL_VPN_INPUT_PORTS`).
- O `gluetun` só está saudável quando o túnel e a DNS interna respondem;
  `slskd` herda o netns e usa o DNS do Gluetun (`/etc/resolv.conf` com
  `nameserver 127.0.0.1`), sem consultar o resolv.conf do host.

Pré-requisitos no host Proxmox (`soyoz`), no CT 230:

- `/etc/pve/lxc/230.conf` com `lxc.cgroup2.devices.allow: c 10:200 rwm` e
  `lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file 0 0`
  (backup `/root/ct230.conf.bak.pre-tun`). Depois de editar, `pct reboot 230`
  (o device não aparece no container já rodando).
- `pasta`/`slirp4netns` funcionam na LXC com o `/dev/net/tun` concedido e
  `slirp4netns` instalado; o Gluetun usa a rede bridge `slskd_default`
  (`10.89.0.0/24`).

> Nota: `podman-compose` 1.2 emite `Error: creating container storage: the
> container name "..." is already in use` ao rodar `up -d` com containers
> já existentes, mas em seguida executa `podman start` e termina com código
> 0. É benigno; confira o estado com `podman ps`.

Ao atualizar uma instalação existente, confira:

1. `slskd.yml` usa `integrations:` (plural) e `transfers.upload` (não
   `integration:` nem `limits:`), conforme o schema atual do `slskd`.
2. `slskd.yml` não contém `${SLSKD_USERNAME}` e afins; as credenciais estão
   no `.env` com os nomes `SLSKD_SLSK_*` / `SLSKD_*`.
3. `.env` aponta `MUSIC_BASE_PATH=/mnt/transpeed1/Music`.
4. O compose sobe com `SLSKD_CONFIG=/app/config/slskd.yml`; sem isso o
   `slskd` procuraria o YAML em outro caminho (por exemplo `/app/slskd.yml`).
5. `slskd.yml` tem `web.authentication.api_keys.droppedneedle.key` e
   `...explo.key` com chave real (16–255 caracteres), `role: readwrite` e
   chaves **distintas** por cliente; a chave do DN precisa bater com a
   cadastrada no DroppedNeedle (URL `http://10.10.10.230:5030`) e a do Explo
   com `SLSKD_API_KEY` em `/opt/explo/state/.env` na LXC `player`. O `cidr`
   do DN precisa incluir `10.10.10.66/32` e `10.89.0.0/24`; o do Explo,
   `127.0.0.1/32,::1/128,10.10.10.230/32,10.10.10.66/32,10.0.3.179/32,10.89.0.0/24`
   (IPs diretos + origem vista pelo slskd através da porta publicada do
   Gluetun).

Healthcheck manual/agendado (o Podman rootless sem systemd user não atualiza
`health` sozinho até rodar o check):

```sh
export XDG_RUNTIME_DIR=/run/user/1000
podman healthcheck run gluetun slskd downtify
```

Cron do usuário `juca` na LXC (três linhas separadas porque
`podman healthcheck run` aceita **um** container por invocação; antes a linha
com três nomes mantinha o `slskd` em `(starting)`):

```cron
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run gluetun >/dev/null 2>&1
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run slskd >/dev/null 2>&1
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run downtify >/dev/null 2>&1
```

Autostart no boot: `/etc/local.d/music-stack.start` (OpenRC `local`) garante
`/run/user/1000`, sobe o stack do `slskd` (`gluetun` + `slskd`) e o do
`downtify`.

Para atualizar a versão do binário, ajuste `ARG SLSKD_VERSION` no
`Containerfile` (ou passe `--build-arg SLSKD_VERSION=<tag>`); em hosts ARM,
ajuste também `SLSKD_ARCH` (`arm64` ou `arm`).

---

## Funcionamento do hook `flac2opus.sh`

Disparado pelo evento `DownloadDirectoryComplete`:

1. Lê `localDirectoryName` de `SLSKD_SCRIPT_DATA` via `jq` e valida, por
   prefixo e por `realpath`, que o caminho está dentro de `/app/downloads`
   (inclusive contra `..` e links simbólicos).
2. Para cada download **lossless** (ignorando arquivos ocultos):
   `.flac`, `.wav`, `.ape`, `.wv` e `.m4a` **somente quando o `ffprobe`
   confirma `codec_name == alac`**. `.mp3` e `.m4a` AAC (e qualquer lossy
   não listado) **não são tocados** — nada de transcodificação lossy→lossy.
   `.opus`/`.ogg` não entram: pousam como estão.
   - se o `.opus` final já existir e for um Opus válido, remove apenas o
     arquivo original residual (idempotência);
   - renomeia o original para um nome oculto `.{name}.flac2opus.$$.tmp`,
     para que o DroppedNeedle não o veja durante a conversão;
   - converte para um temporário oculto no mesmo diretório
     `.${stem}.opus.tmp.$$.opus` com reamostragem SoX de alta precisão
     (`-af "aresample=48000:resampler=soxr:precision=28"`), `libopus`,
     **`256k` VBR**, esforço máximo `compression_level 10`,
     `-application audio` e `-map_metadata 0`;
   - **sanitiza metadados**: remove chaves de comentário fora de
     `0x20–0x7D` exceto `=` (ex.: a chave `❤` de M4As iTunes, que o
     DroppedNeedle recusa ao regravar tags Vorbis), via remux `-c copy`
     por chave inválida, antes de validar/publicar;
   - valida o temporário com `ffprobe` (codec `opus`, duração > 0 e arquivo
     não vazio);
   - só então faz `mv` atômico para o `.opus` final no mesmo diretório e
     **apaga o original** (só o `.opus` fica); em falha/sinal, descarta o
     temporário e restaura o original.
3. Remove diretórios vazios dentro da pasta baixada (inclusive a própria
   pasta do download se ficar vazia), sem apagar `/app/downloads`.
4. O `.opus` permanece em `downloads`; o DroppedNeedle o importa e tagueia
   para `library` (sem conversão para `.m4a`). O Explo, quando habilitado,
   também observa `downloads`, espera a conversão terminar e move o `.opus`
   para `library/explo`; os dois clientes não devem consumir a mesma fila
   simultaneamente (ver o wrapper de janela exclusiva em `../explo/README.md`).

Bitrate configurável pelo ambiente do container, por exemplo
`OPUS_BITRATE=192k`; o padrão é **`256k` VBR** (qualidade audiófila; Opus
≥112 kbps cai na faixa `mp3_320` da política do DroppedNeedle, então tanto
192k quanto 256k são aceitos por `quality_min=mp3_256`/receita atual).

Teste real do hook no container (2026-12-26): FLAC sintético → `.opus` 48 kHz
~272 kbps VBR válido (original removido); M4A ALAC → `.opus` idem; MP3 320 e
M4A AAC permaneceram byte-a-byte intactos (sem `.opus` gerado).

> ⚠️ **Compatibilidade pendente no patch do DroppedNeedle:** o
> `opus-import.patch` atual ainda trata `.mp3` e `.m4a` como "convertidos
> para `.opus`" (`CONVERTED_SOURCE_EXTENSIONS`), herança de quando o hook
> convertia lossy. Com o hook agora preservando `.mp3`/AAC, o fallback lossy
> do DN precisará de um ajuste no patch (aceitar o arquivo original quando
> não houver `.opus`); o fluxo **FLAC/lossless** continua 100% funcional e
> foi revalidado E2E em 2026-12-26.

Os 112 `.flac` de `/mnt/transpeed1/Music/share-temp` foram convertidos
in-place para `.opus` 128k VBR historicamente (`ffmpeg -c:a libopus -b:a 128k`),
validados um a um com `ffprobe` antes de apagar o `.flac`; eles permanecem
como estão. Os `.m4a` (41; a `playlist.m3u` referencia 40, todos
presentes), 2 `.mp3` e `playlist.m3u` existentes foram mantidos.

## Gluetun ativo — topologia, portas e firewall

O `gluetun` está **habilitado** no `docker-compose.yaml`:

- Imagem `docker.io/qmcgaw/gluetun:latest@sha256:6de0e8...` (digest indexado
  em 2026-12-23; usar tag + digest para deploy reproduzível).
- `cap_add: [NET_ADMIN]` e `devices: [/dev/net/tun:/dev/net/tun]`; sem isso
  o Gluetun não cria `tun0` na LXC unprivileged/rootless.
- `WIREGUARD_PRIVATE_KEY`/`WIREGUARD_PUBLIC_KEY`/endpoint etc. vêm do `.env`
  da LXC (nunca versionado; o `.env.example` só tem placeholders). O peer
  `10.66.66.7/32` usa o servidor WireGuard da OCI (mesma chave pública de
  servidor do script `oracle-gateway/gerar_peers_OCI.sh`).
- `WIREGUARD_DNS=1.1.1.1` faz o DNS interno do Gluetun resolver via túnel;
  não depende de abrir DNS no firewall da OCI.
- Firewall do Gluetun: INPUT/OUTPUT/FORWARD default DROP; saída liberada em
  `tun0` + endpoint UDP `51820`; `FIREWALL_INPUT_PORTS=5030,5031` abre as
  portas web/API em `eth0`; `FIREWALL_VPN_INPUT_PORTS=50300,50301` abre as
  portas Soulseek em `tun0`.
- `slskd` compartilha o netns (`network_mode: service:gluetun`) e depende do
  `gluetun`; não recebe a chave WireGuard no ambiente.

Na OCI (`ubuntu@155.181.176.184`):

- Peer do Gluetun adicionado na `wg0` com `AllowedIPs = 10.66.66.7/32`
  (backup `/root/wg0.conf.bak.pre-gluetun-*`; aplicado com `wg syncconf`).
- Regras persistidas em `/etc/iptables/rules.v4` (backup
  `/root/rules.v4.bak.pre-gluetun`, `netfilter-persistent save`):
  - `PREROUTING` (nat): `tcp --dport 50300:50301` → `DNAT --to-destination
    10.66.66.7` (substitui o alvo antigo `10.66.66.2`).
  - `FORWARD`: `ACCEPT -d 10.66.66.7/32 -p tcp --dport 50300:50301`.
- A regra antiga de DNAT `:50300/:50301` no host VPN (`10.10.10.23` →
  `10.10.10.230`) ficou legada/ignorada (não é mais o caminho de entrada),
  preservada para facilitar rollback.

Validação feita em 2026-12-23 na LXC:

- `gluetun` e `slskd` `healthy`; `gluetun` cria `tun0` com rota default e IP
  público igual ao da OCI (`155.181.176.184`); DNS/internet OK.
- `slskd` conecta e autentica no Soulseek (`Logged in ... as juca800`) e
  `/health` responde `Healthy` em `127.0.0.1:5030` e `10.10.10.230:5030`.
- Conexão TCP de fora para `155.181.176.184:50300` aceita (DNAT OCI →
  `10.66.66.7` → `tun0` → listener do slskd).
- Após ajustar o `cidr` do `slskd.yml` para incluir `10.89.0.0/24`, não houve
  mais avisos de API key `droppedneedle` não autorizada nos logs.

### Rollback do Gluetun

1. No compose, voltar o `slskd` para `network_mode: host` (sem `depends_on` e
   sem os blocos de `gluetun`; `git`/README antigos têm o histórico), parar o
   `gluetun` e subir o `slskd`.
2. Na OCI, restaurar `/root/rules.v4.bak.pre-gluetun` (ou voltar o DNAT e o
   FORWARD de `50300:50301` para `10.66.66.2`) e salvar com
   `netfilter-persistent save`; restaurar o backup da `wg0.conf` se for
   remover o peer `10.66.66.7/32` (ou removê-lo com `wg set ... peer ...
   remove`).
3. O DNAT legado do host VPN (`10.10.10.23`) continua apontando para
   `10.10.10.230`, então o caminho antigo volta a funcionar.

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
- **DN/Explo recebe `401` do slskd (`slskd rejected the API key`) / busca
  `sources_failed` com 0 candidatos:** a chave em
  `web.authentication.api_keys.droppedneedle.key` (ou `explo.key`) do
  `slskd.yml` real não é a cadastrada no cliente. Ao migrar de pasta, copiar
  o `slskd.yml` **real** da instalação antiga (o `slskd.yml` novo da pasta
  `music/` nasce com o placeholder `change-me-…`, que os clientes não
  aceitam). Conferir sem expor a chave: prefixo (4 chars) + tamanho nos dois
  lados; o log do slskd mostra `Unknown API key beginning with: XXXX` da
  chave que o cliente apresentou. Cada cliente deve ter sua própria chave
  (`droppedneedle` e `explo`), nunca compartilhada.
  Se o log mostrar `Unauthorized request ... IP address 10.89.0.x not
  included in CIDR range(s)`, falta `10.89.0.0/24` no `cidr` da chave (com
  `network_mode: service:gluetun`, a porta publicada chega com origem no IP
  do Gluetun na rede podman, que pode mudar ao recriar o container).
- **Falha de escrita no CIFS:** confirme o dono `101000:101000` no Proxmox e
  o mapeamento de UID do LXC/Podman rootless; não use `:Z` nesses binds.
- **Porta Soulseek:** a `50300` é a porta de escuta; garanta que o `DNAT` na
  OCI aponte para `10.66.66.7` (não `10.10.10.230`/`10.66.66.2`) e que
  `FIREWALL_VPN_INPUT_PORTS=50300,50301` esteja no Gluetun (entrada por
  `tun0`). A porta `50300` **não** é publicada na LXC.
- **Gluetun não fica `healthy` / sem `tun0`:** confirme `/dev/net/tun` no CT
  230 (`ls -l /dev/net/tun`, `lxc.cgroup2.devices.allow c 10:200 rwm` e
  `lxc.mount.entry /dev/net/tun ...` em `/etc/pve/lxc/230.conf`; exige
  `pct reboot 230`), `cap_add: [NET_ADMIN]` no compose e `WIREGUARD_*` no
  `.env` da LXC. `podman logs gluetun` mostra handshake/MTU/firewall; o MTU
  discovery do Gluetun ajusta `tun0` sozinho (sem `NET_RAW`, cai para 1320).
- **Podman travando em `pasta`/`crun`:** confirme que o `/dev/net/tun` do CT
  está concedido; mate processos pendentes (`podman`, `pasta`, `crun`,
  `conmon`) e use `podman build --isolation chroot --network host`. O
  `downtify` segue em `network_mode: host`; o `slskd` usa Gluetun (rede
  bridge `slskd_default`). Não rode `podman-compose` com build sem
  `--isolation chroot`.
- **Vários `podman ps`/`start` pendurados:** processos antigos seguram locks
  de storage/rede; encerre-os antes de subir o serviço.
