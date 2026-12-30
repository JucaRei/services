# Tdarr — Otimização Automática de Mídia (HEVC 10-bit via Intel QSV)

Stack do **Tdarr Server + Node interno (`soyoz-qsv`)** rodando no Proxmox **CT `139` (`archvideo`, `10.10.10.139`)** ao lado do Jellyfin (Docker), usando aceleração de hardware **Intel Quick Sync / VAAPI** (`Intel UHD Graphics 600` — Gemini Lake).

- **Web UI (somente LAN):** `https://tdarr.home.lan` (ou `http://10.10.10.139:8265`)
- **Porta para nós remotos:** `10.10.10.139:8266`
- **Cache temporário (`/temp`):** `/mnt/hd320G/.tdarr-cache` (HD USB local em kernel `exfat` — evita desgaste no eMMC do `soyoz` e tem menor overhead de CPU que NTFS-FUSE).

---

## Por que `soyoz` (+ `nitro` sob demanda) e NÃO Transpeed / NanoPi?

| Host | Hardware | Papel no Tdarr |
|---|---|---|
| **`soyoz` CT `139`** (`10.10.10.139`) | Celeron N4000 + **Intel UHD 600 (QSV HEVC 10-bit)** | **Server + Node 24/7** (`45–90 fps`, ~6 W, B-frames em HEVC 10-bit, acesso direto aos 7 HDs). |
| **`nitro` (notebook)** | Core i5-8300H (8t) + **Intel UHD 630** | **Turbo Node sob demanda** (`docker-compose.node.yaml`) — ~2–3× mais rápido em QSV HEVC 10-bit ou máxima compressão em CPU (`libx265` / `SVT-AV1`). |
| **Transpeed** (`10.10.10.66`) | Allwinner H618 (4× Cortex-A53) | **Somente storage** (`/mnt/transpeed1`, `/mnt/transpeed2`). Sem encoder HEVC em hardware; CPU levaria dias por filme e travaria Forgejo/Navidrome. |
| **NanoPi R3S** (`10.10.10.1`) | RK3566 (2 GB RAM, roteador + 9 LXCs) | **Não usar.** 1 core Cortex-A55 @ 60% faz ~`0.5 fps` (3–5 dias/filme = < 1% de ganho); VPU RKMPP é 8-bit sem B-frames (arquivos 30–50% maiores ou pior qualidade); eMMC de `13 GB` livres e `2 GB` RAM colocam DNS/Caddy/VPN da rede em risco. |

---

## Receita recomendada no Tdarr (máxima qualidade no menor espaço)

### 1. Workers do nó `soyoz-qsv`
- **GPU Transcode Workers:** `1` (evita concorrer com streaming/transcode do Jellyfin)
- **CPU Transcode Workers:** `0` (Celeron N4000 tem apenas 2 cores)
- **Health Check Workers (GPU ou CPU):** `1`
- **Agendamento (opcional):** restringir o nó `soyoz-qsv` para a madrugada (ex.: `01:00–18:00`) se notar disputa com o Jellyfin à noite.

### 2. Flow pronto incluído (`Archive: Max 1080p HEVC 10-bit (QSV) + Dual Audio (7.1 + AAC 2.0)`)
Versionado em `services/tdarr/flows/archive1080pHevc10QsvDualAudio.js` e instalado em `LocalFlowTemplates/homelab/` no container `tdarr` (aparece em **Flows → Templates → Local**):
1. **Resolução > 1080p (4K / 1440p):** reduz para `1080p` em hardware via `scale_qsv=w=1920:h=-1:format=p010le` (preserva proporção CinemaScope, ex.: `3840x1600 → 1920x800`) e codifica em **`hevc_qsv` 10-bit (`main10`, ICQ `24`, preset `slow`)**.
2. **Resolução <= 1080p (H.264 / MPEG4 / VC1):** mantém resolução original (nunca faz upscale) e codifica em **`hevc_qsv` 10-bit (`main10`, ICQ `24`, preset `slow`)**.
3. **Já é `hevc` ou `av1` em <= 1080p:** copia o vídeo intacto (zero perda).
4. **Áudio duplo (Sony 7.1 + TV do quarto 2.0):** **nunca faz downmix nem remove** a faixa surround original (DTS / AC3 / EAC3 / PCM 7.1/5.1), e cria automaticamente uma 2ª faixa **`AAC 2.0` (`160 kbps`)** em `por`/`eng` (ou `und`) caso ainda não exista.
5. **Segurança:** container `.mkv` (preserva todas as legendas `.srt`/`.ass`/`.pgs`) e só substitui o arquivo nos ramos re-encodados se o novo arquivo ficar entre `1%` e `98%` do tamanho original.

> [!TIP] Teste seguro antes da biblioteca inteira
> Crie primeiro uma biblioteca apontando para uma única subpasta pequena (ex.: `/media/orico/Filmes/<pasta-teste>`) com 2–3 arquivos e confira visualmente no Jellyfin (inclusive legendas e faixas de áudio) antes de habilitar as bibliotecas completas.

---

## Scale-to-Zero com proteção anti-transcode (`Sablier` + Keepalive)

Como o Tdarr é usado sob demanda para arquivar mídias e consome ~470 MiB ocioso no CT `139`, o compose inclui o serviço **`sablier`** (`ghcr.io/sablierapp/sablier:1.22.2`, porta LAN `10000`) integrado ao Caddy (`https://tdarr.home.lan`, sessão de `30m`, tema escuro `ghost`).

Para **nunca interromper um transcode** quando a aba do navegador é fechada, o CT `139` roda o timer systemd **`tdarr-sablier-keepalive.timer`** (a cada `2 min`, arquivos em `scripts/tdarr-sablier-keepalive.sh` e `systemd/`):
1. Se o container `tdarr` estiver parado, sai imediatamente (nunca acorda o container).
2. Se detectar processos ativos (`ffmpeg`/`HandBrakeCLI`/`mkvpropedit`/`ffprobe`), atividade recente (`< 10 min`) em `/mnt/hd320G/.tdarr-cache`, nó remoto conectado na porta `:8266` ou CPU > `10%`, renova a sessão no Sablier (`GET /api/strategies/poke?group=tdarr&session_duration=30m`).
3. Após terminar toda a fila e ficar `30m` ocioso, o Sablier para o container com `docker stop` gracioso (`restart: unless-stopped`), liberando ~470 MiB de RAM.

---

## Operação

```bash
# Subir / atualizar no CT 139 (archvideo)
ssh root@10.10.10.5 'pct exec 139 -- sh -c "cd /home/juca/services/tdarr && docker compose up -d"'

# Ver logs e confirmar acesso ao Intel VAAPI/QSV
ssh root@10.10.10.5 'pct exec 139 -- docker logs --tail 40 tdarr'
ssh root@10.10.10.5 'pct exec 139 -- docker exec tdarr ls -la /dev/dri /temp'

# Ligar / desligar Turbo Node sob demanda no notebook (nitro)
cd /media/juca/Data/workspace/MyRepos/services/tdarr
podman-compose -f docker-compose.node.yaml up -d
podman-compose -f docker-compose.node.yaml down
```
