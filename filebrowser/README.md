# FileBrowser Quantum — Gerenciador de Arquivos (7 HDs em RW)

Interface web moderna, leve e 100% gratuita (**Apache-2.0**, `gtstef/filebrowser:2.1.1-stable`) rodando no Proxmox **CT `140` (`share`, `10.10.10.140`)**, com todos os **7 HDs locais e SMB** unificados sob `/srv` (`rw`) para explorar, buscar, mover, renomear, apagar e encontrar arquivos duplicados.

- **Web UI (somente LAN):** `https://files.home.lan` (ou `http://10.10.10.140:8082`)
- **Scale-to-Zero:** gerenciado pelo Sablier no CT `140` (`http://10.10.10.140:10000`, grupo `filebrowser`, sessão `30m`, tema escuro `ghost`, acorda em ~3–5s).
- **Cache (thumbnails/índices):** `/mnt/hd320G/.filebrowser-cache` (HD USB local — zero desgaste no eMMC).

## HDs mapeados em `/srv` (`rw`)

| Pasta na UI | Origem no CT 140 | Disco |
|---|---|---|
| `transpeed-hd1` | `/mnt/transpeed1` | Transpeed `DataExt` (932 GB) |
| `transpeed-hd2` | `/mnt/transpeed2` | Transpeed `BrownHD` (597 GB) |
| `sharecenter-2tb` | `/mnt/hd2tb` | NAS Sharecenter `Volume_2` (1,8 TB) |
| `sharecenter-400g` | `/mnt/hd400g` | NAS Sharecenter `Volume_1` (365 GB) |
| `soyoz-700gb` | `/mnt/700gb` | Soyoz `Drive700` (699 GB) |
| `soyoz-orico` | `/mnt/orico` | Soyoz `Orico` (699 GB) |
| `soyoz-hd320g` | `/mnt/hd320G` | Soyoz `300G` (299 GB) |

## Primeiro acesso

Na primeira inicialização, o FileBrowser Quantum cria o usuário `admin` com senha aleatória exibida no log do container (altere-a em **Configurações → Perfil** após entrar):

```bash
ssh root@10.10.10.5 'pct exec 140 -- docker logs filebrowser | grep -iE "admin|password|generated"'
```
