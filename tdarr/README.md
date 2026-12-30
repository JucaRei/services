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

### 2. Flow recomendado (Tdarr Flows — QSV / VAAPI HEVC 10-bit)
1. **Input File** → **Check Video Codec**: se já for `hevc` ou `av1`, pular (não re-encodar!).
2. **Begin Command** → **Set Video Encoder** (`hevc_vaapi` ou `hevc_qsv`, perfil `main10` / `p010le` 10-bit):
   - Qualidade recomendada: **ICQ `21–23`** (Filmes: `21–22`; Séries/Animes: `22–23`).
   - Áudio: manter **copy** (ou converter apenas faixas gigantes TrueHD/DTS-HD se desejar; preservar legendas `.srt`/`.ass` e múltiplos áudios!).
3. **Execute** → **Check File Size** (exigir que o novo arquivo seja menor que o original, ex.: `<= 95%` do tamanho original).
4. **Replace Original File** (somente após passar no health check e na verificação de tamanho).

> [!TIP] Teste seguro antes da biblioteca inteira
> Crie primeiro uma biblioteca apontando para uma única subpasta pequena (ex.: `/media/orico/Filmes/<pasta-teste>`) com 2–3 arquivos e confira visualmente no Jellyfin (inclusive legendas e faixas de áudio) antes de habilitar as bibliotecas completas.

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
