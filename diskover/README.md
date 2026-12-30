# Diskover + Elasticsearch + Sablier (Scale-to-Zero)

Stack de indexação e busca de arquivos em todos os HDs locais e de rede do homelab, rodando via **Podman rootful** no LXC **`almadocker`** (`10.0.3.114`) no **Transpeed** (`10.10.10.66`).

- **Web UI (somente LAN):** `https://diskover.home.lan` (DNAT `10.10.10.66:5600 → 10.0.3.114:80`)
- **Sablier API (somente LAN):** `http://10.10.10.66:10000` (DNAT `10.10.10.66:10000 → 10.0.3.114:10000`)
- **Caminho em produção no `almadocker`:** `/opt/stacks/diskover/`

---

## HDs mapeados em `/data` (somente leitura)

| Caminho no Diskover | Origem no Host (Transpeed) | Disco / Share |
|---|---|---|
| `/data/hd1` | `/mnt/hd1` | HD USB local `DataExt` (1 TB) |
| `/data/hd2` | `/mnt/hd2` | HD USB local `BrownHD` (640 GB, `LABEL=BrownHD`) |
| `/data/sharecenter_vol1` | `/mnt/net/sharecenter/volume_1` | NAS Sharecenter `Volume_1` (~400 GB, SMB) |
| `/data/sharecenter_vol2` | `/mnt/net/sharecenter/volume_2` | NAS Sharecenter `Volume_2` (~2 TB, SMB) |
| `/data/soyoz_orico` | `/mnt/net/soyoz/Orico` | Proxmox Soyoz `Orico` (~700 GB, SMB) |
| `/data/soyoz_hd320g` | `/mnt/net/soyoz/500GB` | Proxmox Soyoz `hd320G` (~320 GB, SMB) |
| `/data/soyoz_700gb` | `/mnt/net/soyoz/700gb` | Proxmox Soyoz `700gb` (~700 GB, SMB) |

---

## Scale-to-Zero (`Sablier v1.22.2` + Podman)

Como `diskover-es` (Elasticsearch 7.17) consome ~`590 MiB` RAM + CPU continuamente mesmo sem uso:
- `sablier` conecta ao `/run/podman/podman.sock` (`--provider.name=podman`) e gerencia o grupo `diskover` (`diskover-es` + `diskover`).
- Ambos entram no mesmo grupo (`sablier.group=diskover`), pois o `podman-compose` não grava `depends_on` em labels; o Sablier aguarda ambos ficarem `healthy` antes de liberar a tela escura (`ghost`).
- `sablier` usa `restart: always` (sobe no boot via `podman-restart.service`); `diskover` e `diskover-es` usam `restart: unless-stopped` para continuarem dormindo após reboot.
- Sessão padrão: **`30m`** (tempo de sobra para navegar nos índices ou disparar crawls sob demanda).

---

## Operação / Crawl manual

```bash
# Aplicar / atualizar no almadocker
ssh alma-root 'cd /opt/stacks/diskover && podman-compose up -d'

# Disparar um crawl manual de todos os HDs (quando o Diskover estiver acordado)
ssh alma-root 'podman exec diskover python3 /app/diskover/diskover.py -i diskover-homelab /data'
```
