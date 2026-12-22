# `slskd` — Cliente Soulseek self-hosted (LXC Alpine `10.10.10.230`)

Componente de download do fluxo de música self-hosted: o `slskd` roda no LXC
`10.10.10.230` (Proxmox `soyoz`), com Podman rootless, e sai para a rede
Soulseek exclusivamente pelo túnel WireGuard da OCI (`155.181.176.184`).
Depois do download, um hook nativo (`DownloadDirectoryComplete`) converte os
`.flac` para `.opus` (128k VBR) no mesmo diretório de `downloads`; o
DroppedNeedle importa e tagueia o `.opus` em
`/mnt/transpeed1/Music/library`, que o Navidrome escaneia p/ streaming de
música. O Jellyfin desta casa é **só p/ vídeos** (NanoPi/gateway, shares de
filmes/séries/animes) — não escaneia a library de música.

> Equivalente, neste homelab, ao bloco `slskd + Gluetun` do fluxo de
> referência (DroppedNeedle / sonic-bridge / Navidrome / Jellyfin): o
> isolamento de rede é feito pelo túnel WireGuard do gateway OCI em vez do
> Gluetun. O DroppedNeedle está integrado na mesma LXC (`10.10.10.230`) via
> API web/API v0 do `slskd` (`:5030`), usando a pasta `library` como raiz
> gerenciada. Veja `../droppedneedle/README.md`.
>
> O fluxo FLAC → Opus é aceito na importação automática do DroppedNeedle
> (patch `../droppedneedle/patches/opus-import.patch`): o `.opus` fica em
> `downloads` e é importado para `library` sem conversão posterior para
> `.m4a`.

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
                                  │       └─ hook flac2opus.sh (FLAC -> Opus 128k VBR in-place)
                                  ├─ /mnt/transpeed1/Music/share-temp
                                  └─ /mnt/transpeed1/Music/library
                                               │
                                     DroppedNeedle (import .opus)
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
| `docker-compose.yaml` | Orquestração Podman rootless com `network_mode: host` (evita o `pasta` travando no LXC), volumes, healthcheck e `SLSKD_CONFIG=/app/config/slskd.yml`. |
| `.env.example` | Modelo de `.env` (credenciais e `MUSIC_BASE_PATH`). |
| `config/slskd.yml.example` | Configuração no schema atual (`integrations`, `transfers.upload` e `web.authentication.api_keys`), **sem** interpolação de variáveis. |
| `config/scripts/flac2opus.sh` | Hook de pós-download: converte `.flac` → `.opus` 128k VBR no mesmo diretório de `downloads`, valida com `ffprobe`, troca de forma atômica, apaga o `.flac` só após sucesso, restaura em falha e remove diretórios vazios. |

### Credenciais

O `slskd` **não substitui `${VAR}` dentro do YAML**. As credenciais são
passadas pelo `.env` diretamente com os nomes de ambiente que o `slskd` lê:

| Variável | Uso |
| --- | --- |
| `SLSKD_SLSK_USERNAME` / `SLSKD_SLSK_PASSWORD` | Conta Soulseek |
| `SLSKD_USERNAME` / `SLSKD_PASSWORD` | Login da Web UI / API |
| `MUSIC_BASE_PATH` | Base dos binds do Transpeed (padrão `/mnt/transpeed1/Music`) |

A chave de API usada pelo DroppedNeedle fica em `config/slskd.yml`
(`web.authentication.api_keys.droppedneedle.key`), porque o `slskd` também
não interpola ambiente nessa parte do YAML. Ela não é versionada; o
`slskd.yml.example` traz apenas um placeholder. O `cidr` restringe a chave a
`127.0.0.1/32,::1/128` (o DroppedNeedle roda na mesma LXC, com host network).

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

# 4. Compilar a imagem e subir o compose
#    (isolation chroot é obrigatório no Podman rootless dentro desta LXC;
#     o pasta do Podman trava, por isso o compose usa network_mode: host)
podman build --isolation chroot --network host \
  -t localhost/slskd-ffmpeg:latest -f Containerfile .
# Com userns_mode: keep-id, config/ e data/ devem pertencer a juca:juca
# (1000:1000 real do host); NÃO use `podman unshare chown -R` neles.
podman-compose up -d
podman logs --tail 25 slskd

# 5. Verificar
podman ps
podman logs -f slskd
curl -s http://127.0.0.1:5030/health
```

O compose usa `network_mode: host`: o `slskd` escuta direto na LXC em
`5030` (HTTP/Web UI), `5031` (HTTPS self-signed) e `50300` (Soulseek). Não há
mapeamento `ports:` do Podman; o DNAT da OCI deve apontar para
`10.10.10.230`. Em rootless Podman neste LXC, o backend `pasta` trava; por
isso não use rede bridge do Podman para este serviço.

Ao atualizar uma instalação existente, confira:

1. `slskd.yml` usa `integrations:` (plural) e `transfers.upload` (não
   `integration:` nem `limits:`), conforme o schema atual do `slskd`.
2. `slskd.yml` não contém `${SLSKD_USERNAME}` e afins; as credenciais estão
   no `.env` com os nomes `SLSKD_SLSK_*` / `SLSKD_*`.
3. `.env` aponta `MUSIC_BASE_PATH=/mnt/transpeed1/Music`.
4. O compose sobe com `SLSKD_CONFIG=/app/config/slskd.yml`; sem isso o
   `slskd` procuraria o YAML em outro caminho (por exemplo `/app/slskd.yml`).
5. `slskd.yml` tem `web.authentication.api_keys.droppedneedle.key` com uma
   chave real (16–255 caracteres) e `role: readwrite`; a chave precisa bater
   com a cadastrada no DroppedNeedle (URL `http://127.0.0.1:5030`).

Para atualizar a versão do binário, ajuste `ARG SLSKD_VERSION` no
`Containerfile` (ou passe `--build-arg SLSKD_VERSION=<tag>`); em hosts ARM,
ajuste também `SLSKD_ARCH` (`arm64` ou `arm`).

---

## Funcionamento do hook `flac2opus.sh`

Disparado pelo evento `DownloadDirectoryComplete`:

1. Lê `localDirectoryName` de `SLSKD_SCRIPT_DATA` via `jq` e valida, por
   prefixo e por `realpath`, que o caminho está dentro de `/app/downloads`
   (inclusive contra `..` e links simbólicos).
2. Para cada download **conversível** (ignorando arquivos ocultos):
   `.flac`, `.mp3`, `.m4a`, `.wav`, `.ape`, `.wv` — ou seja, FLAC (preferido)
   e, quando não há FLAC, o melhor lossy que o DroppedNeedle baixou
   (MP3 320, M4A/AAC, MP3 256). `.opus`/`.ogg` não entram: pousam como estão.
   - se o `.opus` final já existir e for um Opus válido, remove apenas o
     arquivo original residual (idempotência);
   - renomeia o original para um nome oculto `.{name}.flac2opus.$$.tmp`,
     para que o DroppedNeedle não o veja durante a conversão;
   - converte para um temporário oculto no mesmo diretório
     `.${stem}.opus.tmp.$$.opus` com `libopus`, `128k` VBR, esforço máximo
     `compression_level 10` e `-application audio`, preservando metadados;
   - **sanitiza metadados**: remove chaves de comentário fora de
     `0x20–0x7D` exceto `=` (ex.: a chave `❤` de M4As iTunes, que o
     DroppedNeedle recusa ao regravar tags Vorbis), via remux `-c copy`
     por chave inválida, antes de validar/publicar
     (é o teto de qualidade/espaço do libopus nessa taxa; abaixo de ~112 kbps
     o Opus sai da faixa `mp3_320` e a política `quality_min` rejeita);
   - valida o temporário com `ffprobe` (codec `opus`, duração > 0 e arquivo
     não vazio);
   - só então faz `mv` atômico para o `.opus` final no mesmo diretório e
     **apaga o original** (só o `.opus` fica); em falha/sinal, descarta o
     temporário e restaura o original.
3. Remove diretórios vazios dentro da pasta baixada (inclusive a própria
   pasta do download se ficar vazia), sem apagar `/app/downloads`.
4. O `.opus` permanece em `downloads`; o DroppedNeedle o importa e tagueia
   para `library` (sem conversão para `.m4a`).

Bitrate configurável pelo ambiente do container, por exemplo
`OPUS_BITRATE=96k`; o padrão é `128k` (recomendado para manter a faixa de
qualidade).

Testes reais do hook no container: FLAC, MP3 320, M4A e WAV sintéticos →
arquivo único `.opus` válido no mesmo diretório, original apagado; MP3 com
metadado `❤=1` → chave removida, demais tags preservadas; FLAC corrompido
restaurado; path com `..` ignorado.

Os 112 `.flac` de `/mnt/transpeed1/Music/share-temp` foram convertidos
in-place para `.opus` 128k VBR com a mesma receita (`ffmpeg -c:a libopus -b:a
128k -vbr on -compression_level 10`), validados um a um com `ffprobe` antes de
apagar o `.flac`. Os `.m4a` (41; a `playlist.m3u` referencia 40, todos
presentes), 2 `.mp3` e `playlist.m3u` existentes foram mantidos.

## Gluetun (preparado, desabilitado)

A rota atual do Soulseek sai pela `wg0` do gateway OCI (`10.10.10.23`), que é
a preferida hoje. O bloco `gluetun` e o `network_mode: service:gluetun` estão
**comentados** no `docker-compose.yaml`, com variáveis `GLUETUN_*`/
`WIREGUARD_*` documentadas (vazias) no `.env.example`. Para usar um dia:
descomentar os dois blocos e preencher o `.env` — sem chaves no repo. Em LXC
unprivileged o Gluetun exige `NET_ADMIN` + `/dev/net/tun`; se não houver,
mantenha a rota pelo gateway.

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
- **DN recebe `401` do slskd (`slskd rejected the API key`) / busca
  `sources_failed` com 0 candidatos:** a chave em
  `web.authentication.api_keys.droppedneedle.key` do `slskd.yml` real não é
  a cadastrada no DN. Ao migrar de pasta, copiar o `slskd.yml` **real** da
  instalação antiga (o `slskd.yml` novo da pasta `music/` nasce com o
  placeholder `change-me-…`, que o DN não aceita). Conferir sem expor a
  chave: prefixo (4 chars) + tamanho nos dois lados; o log do slskd mostra
  `Unknown API key beginning with: XXXX` da chave que o DN apresentou.
- **Falha de escrita no CIFS:** confirme o dono `101000:101000` no Proxmox e
  o mapeamento de UID do LXC/Podman rootless; não use `:Z` nesses binds.
- **Porta Soulseek:** a `50300` é a porta de escuta; garanta que o DNAT na OCI
  aponte para `10.10.10.230` e que o tráfego do LXC saia pela `wg0`.
- **Podman travando em `pasta`/`crun`:** mate os processos pendentes
  (`podman`, `pasta`, `crun`, `conmon`), use `podman build --isolation chroot`
  e mantenha `network_mode: host` no compose. Não rode `podman-compose` com
  build sem `--isolation chroot`.
- **Vários `podman ps`/`start` pendurados:** processos antigos seguram locks
  de storage/rede; encerre-os antes de subir o serviço.
