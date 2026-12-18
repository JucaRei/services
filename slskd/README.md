# Stack de Música Self-Hosted (`slskd` + `navidrome`)

Arquitetura modular para baixar músicas via rede Soulseek (`slskd`) protegida pelo túnel WireGuard da Oracle Cloud (`oraserver`), mantendo o streaming (`navidrome`) direto na rede local com baixa latência e acesso compartilhado com o Jellyfin.

- **`slskd` (`10.10.10.23` — LXC `vpn` no Proxmox `soyoz`):** Cliente Soulseek web saindo exclusivamente pela interface `wg0`.
- **`navidrome` (Transpeed 8K16-T):** Servidor de música (API Subsonic) + transcode de áudio sob demanda (FLAC → Opus/MP3), lendo diretamente do disco local (`/mnt/hd1/Musicas/library`).

---

## 1. Pré-requisito de Rede: Reservas Estáticas no DHCP (OpenWrt)

Para garantir que o inventário do Ansible, as regras de firewall/VPN e o proxy reverso do Caddy nunca quebrem após reinicializações, fixe os IPs dos hosts no DHCP do **NanoPi R3S** (`10.10.10.1`):

1. Acesse o LuCI (`http://10.10.10.1`) -> **Network** -> **DHCP and DNS** -> aba **Static Leases** (ou edite `/etc/config/dhcp`).
2. Garanta as reservas estáticas (`config host`) para:
   - **LXC `vpn` (`soyoz`):** `10.10.10.23`
   - **LXC `jellyfin` / Caddy (`soyoz`):** `10.10.10.27`
   - **Transpeed 8K16-T:** Reserve um IP fixo na faixa `10.10.10.0/24` (ex: `10.10.10.28`) vinculado ao MAC address da interface Ethernet.
3. Reinicie o serviço DNS/DHCP no OpenWrt:
   ```sh
   service dnsmasq restart
