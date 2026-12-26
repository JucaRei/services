# `Downtify` — fonte alternativa de downloads (LXC Alpine `10.10.10.230`)

Downtify 3.16.1 roda na mesma LXC `10.10.10.230` do `slskd`, com Podman
rootless (`juca`), `network_mode: host` e `userns_mode` padrão (root do
container mapeado para `juca` no host). Serve como fonte alternativa para
músicas que não estão no Soulseek: YouTube Music, YouTube e SoundCloud
(lossy, ~128–160 kbps no yt-dlp). O `slskd` + `DroppedNeedle` continuam
sendo o caminho de qualidade (lossless → Opus 256k VBR SoX; MP3/AAC
intactos) e o `bliss-bridge` no Navidrome segue cuidando do
ranking/playlist semanal.

A UI fica em `http://10.10.10.230:8000` e, com TLS interno do Caddy, em
`https://downtify.home.lan` (o DNS `*.home.lan` já aponta para o gateway
`10.10.10.27`).

> **Estado dos providers (2026-12-26):** `soundcloud` foi validado ponta a
> ponta; `youtube-music`/YouTube voltaram a funcionar após o CT 230 passar a
> sair pela WAN residencial TIM (`gateway 10.10.10.1`) em vez da rota
> `10.10.10.23`/OCI — busca e streaming de faixa do YouTube Music testados
> com sucesso sem cookies (o `slskd` continua saindo **só** pela OCI
> `155.181.176.184` via Gluetun/tun0, kill switch ativo). A ordem atual de
> providers é `["soundcloud","youtube-music"]`; cookies do YouTube não estão
> configurados (`/api/cookies` → `configured=false`) e só são necessários
> para conteúdo com bot-check/idade restrita. Para usar cookies, veja
> **Stream sem download / Saved Links / Cookies** abaixo. O download de
> teste do SoundCloud foi removido da library.

> **Stream-Only / Saved Links (ouvir sem gravar na library):** o Downtify
> 3.16.1 tem player/streaming embutido sem persistir faixa na biblioteca:
> - `GET /api/stream?video_id=…` devolve uma URL direta temporária (não
>   grava nada em disco);
> - `GET /api/stream/file?video_id=…` baixa sob demanda para
>   `/data/stream_cache` (rootfs local da LXC, LRU limitado por
>   `DOWNTIFY_STREAM_CACHE_MB=256`) e serve com suporte a seek; **não cria
>   arquivo em `/downloads`/library**.
> - `/api/library/saved-links` (`GET`/`PUT`/`DELETE`) salva links de
>   playlist/álbum só para o usuário da UI, **sem baixar nada**.
>
> Teste real em 2026-12-26: busca YouTube Music (20 resultados) e
> `GET /api/stream/file?video_id=…` com `Range` retornaram `206
> audio/mp4` (1 MiB lidos), apenas 3,3 MB em `data/stream_cache`, e nenhum
> arquivo novo em `/mnt/transpeed1/Music/library`.

> Equivalente ao `Downtify → library` do diagrama alvo: os downloads saem
> organizados em `Artist/Album` direto em `/mnt/transpeed1/Music/library`,
> que é a pasta que o Navidrome escaneia. O Jellyfin desta casa é só vídeos.

---

## Arquitetura e armazenamento

```text
YouTube/SoundCloud/... -> Downtify :8000 (LXC 230)
                              ├─ /data (rootfs local: SQLite, settings, yt-dlp, caches)
                              ├─ /downloads = /mnt/transpeed1/Music/library (CIFS)
                              └─ /slskd     = /mnt/transpeed1/Music/downloads (CIFS, opcional)
                                                     │
                                              Navidrome (player, :4533) escaneia a library
```

| Volume no container | Caminho no host (LXC 230) | Uso |
| --- | --- | --- |
| `/data` | `./data` (local, `:Z`) | SQLite (`/data`), settings, `yt-dlp` (`in-progress`/`completed`), caches de transcode/stream |
| `/downloads` | `/mnt/transpeed1/Music/library` | destino final organizado em `Artist/Album`; bind CIFS **sem** `:Z` |
| `/slskd` | `/mnt/transpeed1/Music/downloads` | pasta do `slskd` para a fonte opcional Soulseek; CIFS **sem** `:Z` |

- Os binds do CIFS (`downloads`, `library`) **nunca** usam `:Z`; apenas o
  diretório local `./data` usa.
- `network_mode: host` foi mantido como opção simples e já validada: o
  container escuta direto em `:8000` na LXC e não precisa da rede bridge do
  Podman. A LXC só passou a ter `pasta`/`slirp4netns` funcionando depois da
  instalação do `slirp4netns` e da concessão de `/dev/net/tun` ao CT 230
  (para o Gluetun do slskd), então uma migração futura para bridge não é mais
  bloqueada por isso.
- Sem `userns_mode: keep-id`: a imagem roda como root dentro do container
  rootless, que o Podman mapeia para `juca` (UID 1000) no host, então `./data`
  e o CIFS ficam graváveis por `juca`.
- `YTDLP_DIR` fica em `/data/ytdlp` (rootfs local, 27 GB livres); o
  `move_into_place` do Downtify copia para um nome oculto
  (`.<arquivo>.downtify-moving`) ao lado do destino e só então faz `rename`,
  então o Navidrome nunca vê arquivo pela metade.

### Onde ficam os segredos

- A senha inicial é `admin` / `downtify`; foi trocada no deploy e a senha
  real fica **somente** na LXC em
  `~/workspace/lab/services/music/downtify/admin-credentials.txt` (modo
  `600`, ignorado pelo git). O valor nunca vai para o repo, docs ou prompts.
- Cookies do YouTube (`cookies.txt`), chave de API do `slskd` e credenciais
  do Navidrome/Subsonic ficam apenas no SQLite local em `./data` (ou em
  arquivo montado só na máquina, se preferir `DOWNTIFY_COOKIES_FILE`).
- Reset de emergência da senha do admin (sem apagar músicas):

  ```sh
  podman exec downtify python main.py auth-reset
  ```

---

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.yaml` | Serviço Podman rootless com `network_mode: host`, `env_file`, healthcheck via Python/`/api/health` definido no compose (a imagem 3.16.1 não traz `HEALTHCHECK` próprio) e volumes local/CIFS. |
| `.env.example` | Modelo de `.env` (`TZ`, `MUSIC_BASE_PATH`, `DOWNTIFY_TRUSTED_PROXIES`); sem segredos. |
| `data/` | Runtime persistido no rootfs (SQLite, caches, `yt-dlp`); conteúdo ignorado pelo git. |
| `admin-credentials.txt` | Credencial do admin (`admin` + senha definida no deploy), **não versionado**. |

---

## Deploy / operação no LXC

No LXC `10.10.10.230`, como `juca`:

```sh
cd ~/workspace/lab/services/music/downtify

# 1. Na primeira vez: criar .env e diretório local de dados
cp -n .env.example .env
$EDITOR .env
mkdir -p data

# 2. Subir (a imagem é a 3.16.1 fixada; pull só quando atualizar)
podman-compose pull
podman-compose up -d

# 3. Verificar
podman ps
podman healthcheck run downtify
curl -s http://127.0.0.1:8000/api/health
curl -s http://127.0.0.1:8000/api/version
podman logs --tail 30 downtify
```

Autostart no boot da LXC já configurado em
`/etc/local.d/music-stack.start` (OpenRC `local`, via `sudo`): o script
garante `/run/user/1000`, sobe `gluetun`+`slskd` na pasta do `slskd` e
`downtify` na pasta do `downtify`. O healthcheck do Podman rootless só
atualiza o status quando é executado (sem systemd user), então há um cron do
`juca`:

```cron
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run gluetun slskd downtify >/dev/null 2>&1
```

Nota: `podman-compose` 1.2 pode imprimir `container name ... already in use`
ao rodar `up -d` com o container já existente, mas em seguida executa
`podman start` e termina com código 0; é benigno.

### Atualizar a versão

Edite a tag fixa em `docker-compose.yaml` (ex.: `3.16.1` → próxima versão),
copie o arquivo para a LXC, faça backup do SQLite em `./data` e rode
`podman-compose pull && podman-compose up -d`. Evite `:latest` em produção
para manter o deploy reproduzível.

### Backup do estado

O estado que não é derivável das músicas/segredos é o SQLite/settings em
`./data` (e `admin-credentials.txt`). Faça backup dentro da LXC (não no
CIFS), idealmente com o container parado:

```sh
tar -C ~/workspace/lab/services/music/downtify -czf ~/downtify-data-$(date +%F).tgz data
```

---

## Acesso HTTPS pelo Caddy (harden `10.10.10.27`)

O `caddy/Caddyfile` do gateway publica:

```caddyfile
downtify.home.lan {
    import crowdsec_protect
    reverse_proxy 10.10.10.230:8000
    tls internal
}
```

O `DOWNTIFY_TRUSTED_PROXIES=10.10.10.27` no `.env` faz o Downtify confiar
nos headers `X-Forwarded-*` do Caddy (cookie `Secure` e rate-limit pelo IP
real do cliente). Recarregar o Caddy sem downtime:

```sh
docker exec caddy-proxy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker exec caddy-proxy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
```

---

### Stream sem download, providers e cookies do YouTube

- **Providers:** a ordem persistida é `soundcloud` e depois `youtube-music`
  (`audio_providers` em `data/settings.json`). Ajuste em **Settings →
  Providers** se quiser priorizar YouTube Music.
- **Ouvir sem baixar:** use a busca/player embutido da UI (endpoints
  `/api/stream` e `/api/stream/file`); o áudio fica temporariamente em
  `/data/stream_cache` e é descartado por LRU, sem tocar em `/downloads`.
  **Saved Links** em `/api/library/saved-links` guarda playlists/álbuns
  apenas como referência, sem download.
- **Cookies do YouTube (passo exato, só se o bot-check aparecer):** na UI
  faça login em `https://downtify.home.lan`, abra **Settings → YouTube
  cookies**, clique para enviar/escolher o `cookies.txt` no formato Netscape
  e salve. O arquivo fica em `/data` (rootfs local da LXC, Volume `./data`,
  ignorado pelo git) e **nunca** deve ir para o repo/prompts/docs. A API
  equivalente é `POST /api/cookies` com o conteúdo bruto do `cookies.txt`
  (e `GET /api/cookies` mostra só metadados/health, `DELETE /api/cookies`
  remove). Se `DOWNTIFY_COOKIES_FILE` estiver definido no ambiente, o upload
  pela UI fica bloqueado (`locked=true`) e o caminho é gerenciado pelo
  deploy. Cookies não são necessários para o fluxo normal atual pela WAN
  residencial, mas resolvem trilhas com “Sign in to confirm you're not a
  bot”/restrição de idade.

## Integrações opcionais

- **slskd como fonte:** a pasta de downloads do `slskd` já está montada em
  `/slskd`. Para usar, crie uma API key `downtify` (`role: readwrite`, ex.:
  `cidr: 127.0.0.1/32,10.89.0.0/24`) no `slskd.yml` (valor só na máquina),
  abra **Settings → slskd (Soulseek)**, informe `http://127.0.0.1:5030`, a
  chave e o `Download folder` `/slskd`. O `cidr` precisa incluir
  `10.89.0.0/24` porque o slskd roda no netns do Gluetun e a porta publicada
  chega com origem na rede podman do Gluetun (o IP pode variar, ex.:
  `10.89.0.3`, `10.89.0.5`). Atenção: o `DroppedNeedle` (na player) também
  consome `/mnt/transpeed1/Music/downloads`; evite deixar os dois importando
  os mesmos arquivos ao mesmo tempo (prefira o fluxo DN/slskd para qualidade).
- **Navidrome:** não é necessário configurar a integração Subsonic: a
  library é a mesma pasta que o Navidrome escaneia (sync a cada 1 h). Se
  quiser que o Downtify crie playlists no Navidrome, configure em
  **Settings → Navidrome** (URL `http://10.10.10.66:4533`; credenciais só
  no runtime) e desligue a importação de M3U para evitar duplicatas.
- **YouTube bloqueando datacenter:** se aparecer challenge/login wall, faça
  upload de `cookies.txt` em **Settings → YouTube cookies** (fica em
  `/data`, não no repo). `DOWNTIFY_FORCE_IPV4=1` pode ajudar se IPv6 falhar.
- **Outra origem de download:** o padrão `organize_by_artist` +
  `organize_by_album` grava `Artist/Album/...`; o formato padrão é `mp3`
  320; ajuste em **Settings → Downloads & files** conforme o uso.

---

## Validação feita no deploy

- `/api/health` → `{"status":"ok","version":"3.16.1"}` e `/api/version`
  responderam em `127.0.0.1:8000` e via HTTPS `https://downtify.home.lan`.
- `POST https://downtify.home.lan/api/auth/login` (com `SNI`/`Host` corretos
  para o TLS interno do Caddy) retornou `200` com `signed_in: true` usando a
  credencial nova; a senha inicial `admin`/`downtify` foi trocada e a nova
  ficou só em `admin-credentials.txt` na LXC (o login inicial `admin` já não
  vale).
- `DOWNTIFY_TRUSTED_PROXIES=10.10.10.27` aceito; `podman exec downtify id`
  confirmou execução mapeada para `juca` no host (sem `keep-id`).
- Escrita real no CIFS em `/downloads` (arquivo de teste removido em
  seguida) e leitura de `/slskd` validadas.
- **E2E SoundCloud:** uma faixa real foi baixada em
  `library/Kevin MacLeod/...` (ffprobe: 120,6 s, ~321 kbps, tags OK),
  validada e depois apagada via API, com fila e diretórios vazios limpos.
- **YouTube/YouTube Music:** estava bloqueado pelo IP da OCI com bot-check;
  após a troca do gateway do CT 230 para `10.10.10.1` (WAN TIM, 2026-12-26),
  busca e streaming do YouTube Music funcionaram sem cookies. `slskd`
  permanece no IP da OCI (`155.181.176.184`) pelo Gluetun. Cookies continuam
  opcionais para conteúdo restrito, via **Settings → YouTube cookies**.
- Healthcheck do compose executado com `podman healthcheck run downtify`
  (status `healthy`); o `.metadata/` criado pela UI na library é interno do
  Downtify (metadados/imagens de artista) e fica oculto para o scanner do
  Navidrome. Após a migração do Podman rootless para overlay+fuse-overlayfs
  (2026-12-26), o container `downtify` foi recriado e validado de novo
  (`/api/health` ok, stream YouTube Music ok).

---

## Troubleshooting

- **Container fica `Up (starting)`:** o healthcheck do compose não rodou
  ainda; rode `podman healthcheck run downtify` ou aguarde o cron.
- **`podman-compose up` trava:** verifique se não há `pasta` pendurado de
  outro `podman run` com rede bridge (`ps -ef | grep pasta`); mate o processo
  e rode de novo. O `downtify` está em `network_mode: host` e o
  `/dev/net/tun` do CT 230 já está concedido (pasta funciona para o Gluetun
  do slskd).
- **YouTube retorna “Sign in to confirm you're not a bot”:** primeiro confira
  se o CT 230 está com gateway `10.10.10.1` (`ip route` na LXC 230; o IP
  residencial deve aparecer no `podman exec downtify ... ifconfig.me`). Se
  ainda aparecer challenge, adicione `cookies.txt` em **Settings → YouTube
  cookies** (fica em `/data`) ou use SoundCloud. Cookies nunca vão para o
  repo.
- **Não vejo a música no Navidrome:** confirme o arquivo em
  `/mnt/transpeed1/Music/library/Artist/Album/` e force um scan do
  Navidrome (ou aguarde `ND_SCANSCHEDULE=1h`).
- **Erro 403/redirect ao entrar via `downtify.home.lan`:** confira se o
  Caddy está apontando para `10.10.10.230:8000` e se
  `DOWNTIFY_TRUSTED_PROXIES` contém `10.10.10.27` (o IP de origem do
  container Caddy na bridge Docker).
- **Perdi a senha do admin:** `podman exec downtify python main.py
  auth-reset` e faça login com `admin`/`downtify`, trocando em seguida.
