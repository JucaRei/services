# 🛡️ OpenWRT / FriendlyWrt 24.10 - Guia de Configuração e Backup

Repositório de backup comentado e documentado de todas as configurações do roteador **NanoPi R3S** (FriendlyWrt / OpenWrt 24.10) integrado aos containers **LXC** (`dns01`, `dns02`, `unbound`).

---

## 📁 Índice dos Arquivos de Configuração (`/etc/config/`)

| Arquivo | Descrição | O que foi Otimizado / Melhorado |
|---|---|---|
| [**`wireless`**](wireless) | Wi-Fi 5GHz (Comfast), 2.4GHz Wi-Fi 6 (Edup) e Mesh 802.11s | 802.11r/k/v (Fast Roaming), canal 153 limpo, WPA2/WPA3 misto, DTIM 3 |
| [**`dhcp`**](dhcp) | Servidor DHCP, Dnsmasq e odhcpd | Sem vazamento IPv6 (`dns_service '0'`), `strict_order '1'`, comentários UCI válidos |
| [**`network`**](network) | Interfaces de rede (`lan`, `wan` PPPoE, `wan6`, bridge `br-lan`) | DNS fallback `1.1.1.1` para o roteador, `peerdns '0'`, MTU 1492 |
| [**`firewall`**](firewall) | Regras de firewall (`fw4` / nftables) | Bloqueio de DNS externo na WAN (Chromecast/FireTV forçados no Technitium) |
| [**`system`**](system) | Sistema, fuso horário e NTP | IPs numéricos diretos (NTP.br e Cloudflare) para eliminar deadlocks pós-queda de energia |
| [**`lxc-auto`**](lxc-auto) | Inicialização automática dos containers no boot | `autostart '1'` nos 9 LXC ativos (`unbound`, `dns01`, `dns02`, `harden`, `monitor`, `helper`, `rdesk`, `netutils`, `vpn`); `media`/`video` ficam parados |
| [**`rc.local`**](rc.local) | Afinidade de IRQ/RPS, montagens NFS/CIFS e controladores cgroup2 | Habilita `+cpuset +cpu +memory +pids +io` no `cgroup.subtree_control` antes do `lxc-auto` |
| [**`lxc-cgroup2-limits`**](lxc-cgroup2-limits) | Hook `lxc.hook.start-host` dos LXCs | Reaplica os `lxc.cgroup2.*` do config no cgroup2 do container no start (contorna o hierarchy legado do `lxc-auto` do OpenWrt) |
| [**`dropbear`**](dropbear) | Servidor de acesso remoto SSH | Porta 22, autenticação segura com chave ou senha |
| [**`uhttpd`**](uhttpd) | Servidor Web da interface gráfica LuCI | Portas 80/443, certificado TLS em Curva Elíptica (P-256), proteção RFC1918 |
| [**`sqm`**](sqm) | Controle de Fila / Bufferbloat (CAKE) | Otimizado para 150M Down / 41M Up PPPoE, ping estável sob carga máxima |
| [**`irqbalance`**](irqbalance) | Balanceamento de IRQs de hardware | Distribui eth0, eth1 e Wi-Fi USB xHCI entre os 4 núcleos do RK3568 |
| [**`usteer`**](usteer) | Assistência a Roaming e BSS Transition | Monitora RSSI e dispara 802.11v BTM para nós Mesh e APs |

---

## 📡 Detalhes e Dicas do Wi-Fi ([`wireless`](wireless))

Sua configuração sem fio está muito bem estruturada utilizando adaptadores USB dedicados:
* **Rede 5GHz (`radio0` - Comfast)**: 
  * Canal **153** (faixa UNII-3: 149 a 165), que opera com potência total sem restrição de DFS (radares de aeroportos/meteorologia).
  * Largura de **80MHz (VHT80)** entregando até 867 Mbps teóricos.
* **Rede 2.4GHz (`radio1` - Edup)**:
  * Canal **11** no padrão moderno **Wi-Fi 6 (HE20)**, ideal para estabilidade de dispositivos móveis e IoT.
* **Fast Roaming (802.11r / 802.11k / 802.11v)**:
  * Ambas as redes compartilham o mesmo `mobility_domain 'e1a1'`. Celulares e notebooks transitam de 5GHz para 2.4GHz instantaneamente ao andar pela casa, sem queda de sinal ou buffering em chamadas.
* **Rede Mesh (`mesh5g`)**:
  * Padrão 802.11s com criptografia SAE (WPA3) para interligar outros pontos da malha sem fio.

---

## 🔄 Como Restaurar as Configurações no Roteador

Se você reinstalar ou resetar o NanoPi R3S, basta enviar os arquivos desta pasta para o roteador via `scp`:

```bash
# Executado a partir do seu PC (na pasta services/unbound/openwrt):
scp wireless dhcp network firewall system lxc-auto dropbear uhttpd sqm irqbalance usteer root@10.10.10.1:/etc/config/
scp rc.local root@10.10.10.1:/etc/rc.local
scp lxc-cgroup2-limits root@10.10.10.1:/usr/bin/lxc-cgroup2-limits
ssh root@10.10.10.1 'chmod 755 /etc/rc.local /usr/bin/lxc-cgroup2-limits'

# Em seguida, no terminal do OpenWrt, reinicie os serviços essenciais:
ssh root@10.10.10.1
/etc/init.d/sysntpd restart
/etc/init.d/dnsmasq restart
/etc/init.d/network restart
/etc/init.d/firewall restart
/etc/init.d/uhttpd restart
/etc/init.d/lxc-auto restart
/etc/init.d/sqm restart
/etc/init.d/irqbalance restart
/etc/init.d/usteer restart
wifi reload
```

---

## 🚦 Limites de Recursos dos LXCs (cgroup2)

O `lxc-auto` do OpenWrt monta o hierarchy legado (`/sys/fs/cgroup/systemd`) e o LXC 6 ignora `lxc.cgroup2.*` no start (`Ignoring cgroup2 limits on legacy cgroup system`). Por isso os limites reais ficam em `/opt/lxc/<nome>/config` e são aplicados pelo hook `/usr/bin/lxc-cgroup2-limits <nome>` (`lxc.hook.start-host`), depois que o `rc.local` habilita os controladores no cgroup2:

```sh
echo "+cpuset +cpu +memory +pids +io" > /sys/fs/cgroup/cgroup.subtree_control
```

| Recurso | Config no LXC | Efeito |
|---|---|---|
| CPU (afinidade) | `lxc.cgroup2.cpuset.cpus = 1` | Fixa todos os LXCs ativos na CPU1 (CPU0/2/3 ficam para IRQ/RPS/Wi-Fi) |
| CPU (peso/cota) | `cpu.weight`, `cpu.max` | DNS prioritário (`400`/`500`), auxiliares com peso baixo e cota (`harden 250`, `helper/monitor/netutils 50` + cotas) |
| Memória | `memory.max`, `memory.swap.max` | Tetos por LXC; `netutils`/`vpn` com `swap.max = 0`; validado sem OOM em Dez/2026 |
| Processos | `pids.max` | `dns01/dns02/harden 512`, `unbound/helper/monitor 384`, `rdesk 320`, `netutils 256`, `vpn 128` |
| I/O (eMMC) | `io.max = 179:0 wbps=16777216` | Limita escrita no disco inteiro (`mmcblk2`, 179:0) a 16 MiB/s por LXC — protege o eMMC; leitura livre |

Validação rápida:

```sh
for n in dns01 dns02 unbound harden helper monitor netutils rdesk vpn; do
  c=/sys/fs/cgroup/lxc.payload.$n
  printf "%-8s pids=%s/%s io=%s\n" "$n" "$(cat $c/pids.current)" "$(cat $c/pids.max)" "$(tr '\n' ';' < $c/io.max)"
done
```

> [!NOTE]
> `io.weight` não existe neste kernel para o `mmcblk2` (scheduler `mq-deadline`); só `io.max` (blk-throttle) e `io.bfq.weight` (se trocar para `bfq`) estão disponíveis. O limite usa `179:0` (disco inteiro), pois `179:10` (partição) é rejeitado com `No such device`.

---

## 💡 Próximas Recomendações de Melhoria

1. **Restringir SSH apenas por Chave Pública (`authorized_keys`)**:
   Depois de copiar sua chave SSH para `/etc/dropbear/authorized_keys`, altere no [`dropbear`](dropbear) a opção `RootPasswordAuth` para `'off'` para blindar contra tentativas de invasão por senha.
2. **Forçar HTTPS no LuCI ([`uhttpd`](uhttpd))**:
   Se quiser que o navegador sempre abra o painel web de forma criptografada, altere `option redirect_https '1'`.
3. **Monitorar eventos dos limites**: acompanhar `pids.events`/`memory.events` dos LXCs (`max`/`oom_kill`) após upgrades de containers — especialmente `helper` (Dockhand) e `harden` (Caddy/CrowdSec), que usam mais swap.
