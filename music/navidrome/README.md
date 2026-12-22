# `Navidrome` — streaming da library (LXC Alma no Transpeed, a instalar)

Servidor de música (Subsonic/OpenSubsonic) que lê a **mesma library** que o
DroppedNeedle popula (`/mnt/transpeed1/Music/library` via CIFS na LXC 230;
no host Transpeed essa árvore é `/mnt/hd1/Music/`).

> **Estado (2026-12-22): a instalar.** O alvo decidido é uma **LXC AlmaLinux
> no Transpeed** (`10.10.10.66`, host Armbian ARM64, 4 cores/3,8 GiB — ainda
> sem `lxc`/`incus`/`podman` instalados e sem listener em `:4533`). Não é a
> LXC 230 do `slskd`/DroppedNeedle. Ver [`../NOTES.md`](../NOTES.md) §7.

## Topologia

```text
Transpeed (10.10.10.66, Armbian ARM64)
└─ LXC AlmaLinux (a criar)
   └─ navidrome (podman rootless, host net) :4533
      ├─ ./data       → /data   (banco/estado local do Navidrome)
      └─ /mnt/hd1/Music/library (bind do host, ro) → /music
```

| Caminho no host Transpeed | Caminho na LXC | Uso |
| --- | --- | --- |
| `/mnt/hd1/Music/library` | mesmo path, montado na LXC | Áudio importado pelo DroppedNeedle (`.opus` etc.), somente leitura. |
| `~/workspace/lab/services/music/navidrome/data` (dentro da LXC, path a definir no deploy) | `/data` | Banco do Navidrome (local, nunca na library). |

## Instalação na LXC Alma (passos)

1. **Criar a LXC Alma (ARM64)** no Transpeed e entrar nela
   (`systemd` presente — diferente da LXC 230, que é Alpine/OpenRC).
2. **Podman rootless** na LXC: instalar `podman podman-compose` (via `dnf`),
   habilitar linger p/ o serviço do usuário se for usar `podman-restart`
   (`loginctl enable-linger <user>`), ou quadlet/systemd user service.
   Manter `network_mode: host` + `userns_mode: keep-id` +
   `x-podman: {in_pod: false}` como nos outros serviços da stack
   (evita pod/pasta do rootless em LXC).
3. **Bind da library**: montar `/mnt/hd1/Music/library` do host dentro da
   LXC no **mesmo path** (`MUSIC_LIBRARY_PATH`), somente leitura.
4. **Deploy**:
   ```sh
   cd ~/workspace/lab/services/music/navidrome   # path dentro da LXC
   cp -n .env.example .env   # TZ + MUSIC_LIBRARY_PATH=/mnt/hd1/Music/library
   mkdir -p data
   podman-compose up -d
   curl -s http://127.0.0.1:4533/ping
   ```
5. **Primeiro acesso**: criar o admin na UI (`http://10.10.10.66:4533`, ou
   IP/porta que a LXC publicar) e disparar o scan
   (`ND_SCANSCHEDULE=1h` roda depois; o scan inicial é pelo botão/endpoint).

## Notas Alma/SELinux

- Alma tem **SELinux enforcing**: o bind local `./data:/data:Z` usa `:Z`
  (relabel p/ container). Se o bind da library (vindo do host) falhar por
  label, usar `:ro,z` ou `:ro,Z` conforme o erro — testar e registrar aqui.
  Nunca aplicar `:Z` sobre a library inteira sem necessidade: ela é escrita
  pelo DroppedNeedle via Samba a partir da LXC 230.
- `ND_ENABLETRANSCODINGCONFIG=true`: transcode Opus→MP3/AAC é pela UI;
  a imagem oficial já traz `ffmpeg`.
- Healthcheck do compose usa `wget` — confirmar que a imagem
  `deluan/navidrome` o expõe; senão trocar por `curl -f` equivalente.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.yaml` | Serviço Podman rootless (host net, `keep-id`), porta 4533. |
| `.env.example` | Modelo de `TZ` e `MUSIC_LIBRARY_PATH` (path do Transpeed). |
| `data/` | Banco do Navidrome (runtime; conteúdo ignorado pelo git). |
