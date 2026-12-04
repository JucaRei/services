cat << 'EOF' | sudo tee /usr/local/bin/add-wg-peers.sh >/dev/null
#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "Uso: sudo $0 <nome1>:<octeto1> <nome2>:<octeto2> <nome3>:<octeto3>"
  echo "Exemplo: sudo $0 tv-sala:50 notebook:51 tablet:52"
  exit 1
fi

SERVER_PUB="OgeglCyVDwml/gzRYm2w2kLPtf/KM+6ZUMWlw4wi0Cg="
ENDPOINT="jucalab.duckdns.org:51820"
DNS_IP="10.10.10.25"
WG_CONF="/etc/wireguard/wg0.conf"

mkdir -p /etc/wireguard/clients

for ITEM in "$@"; do
  NOME="${ITEM%%:*}"
  OCTETO="${ITEM##*:}"

  if [[ -z "$NOME" || -z "$OCTETO" || "$NOME" == "$OCTETO" || ! "$OCTETO" =~ ^[0-9]+$ || "$OCTETO" -lt 2 || "$OCTETO" -gt 254 ]]; then
    echo "Erro: Argumento inválido '$ITEM'. Use o formato nome:octeto (entre 2 e 254)."
    exit 1
  fi

  IP="10.66.66.${OCTETO}"

  if grep -q "AllowedIPs = ${IP}/32" "$WG_CONF"; then
    echo "Erro: O IP ${IP} já existe em ${WG_CONF}. Abortando."
    exit 1
  fi

  PRIV=$(wg genkey)
  PUB=$(echo "$PRIV" | wg pubkey)

  echo "$PRIV" > "/etc/wireguard/clients/${NOME}.key"
  echo "$PUB"  > "/etc/wireguard/clients/${NOME}.pub"
  chmod 600 "/etc/wireguard/clients/${NOME}.key"

  # 1. Insere PostUp/PostDown persistentes antes do primeiro [Peer] na OCI
  sed -i "0,/^\[Peer\]/s//PostUp = iptables -I FORWARD 4 -i wg0 -o wg0 -s ${IP} -d ${DNS_IP} -p udp --dport 53 -j ACCEPT\nPostUp = iptables -I FORWARD 5 -i wg0 -o wg0 -s ${IP} -d ${DNS_IP} -p tcp --dport 53 -j ACCEPT\nPostUp = iptables -I FORWARD 6 -i wg0 -o wg0 -s ${DNS_IP} -d ${IP} -m state --state RELATED,ESTABLISHED -j ACCEPT\nPostDown = iptables -D FORWARD -i wg0 -o wg0 -s ${IP} -d ${DNS_IP} -p udp --dport 53 -j ACCEPT\nPostDown = iptables -D FORWARD -i wg0 -o wg0 -s ${IP} -d ${DNS_IP} -p tcp --dport 53 -j ACCEPT\nPostDown = iptables -D FORWARD -i wg0 -o wg0 -s ${DNS_IP} -d ${IP} -m state --state RELATED,ESTABLISHED -j ACCEPT\n\n[Peer]/" "$WG_CONF"

  # 2. Adiciona o bloco [Peer] ao final do wg0.conf
  cat << PEER_EOF >> "$WG_CONF"

[Peer]
# ${NOME}
PublicKey = ${PUB}
AllowedIPs = ${IP}/32
PEER_EOF

  # 3. Aplica as regras de firewall em tempo de execução (acima do DROP wg0->wg0)
  iptables -I FORWARD 4 -i wg0 -o wg0 -s "${IP}" -d "${DNS_IP}" -p udp --dport 53 -j ACCEPT
  iptables -I FORWARD 5 -i wg0 -o wg0 -s "${IP}" -d "${DNS_IP}" -p tcp --dport 53 -j ACCEPT
  iptables -I FORWARD 6 -i wg0 -o wg0 -s "${DNS_IP}" -d "${IP}" -m state --state RELATED,ESTABLISHED -j ACCEPT

  # 4. Gera o arquivo .conf do cliente
  cat << CLIENT_EOF > "/etc/wireguard/clients/${NOME}.conf"
[Interface]
Address = ${IP}/32
PrivateKey = ${PRIV}
DNS = ${DNS_IP}

[Peer]
PublicKey = ${SERVER_PUB}
Endpoint = ${ENDPOINT}
AllowedIPs = 0.0.0.0/0, ::/0
PersistentKeepalive = 25
CLIENT_EOF
  chmod 600 "/etc/wireguard/clients/${NOME}.conf"

  echo "Criado: ${NOME} -> ${IP}/32 (/etc/wireguard/clients/${NOME}.conf)"
done

wg syncconf wg0 <(wg-quick strip wg0)
netfilter-persistent save
echo "Concluído: 3 peers sincronizados sem derrubar conexões ativas."
EOF
sudo chmod +x /usr/local/bin/add-wg-peers.sh

# sudo /usr/local/bin/add-wg-peers.sh tv-sala:50 notebook:51 tablet:52
# sudo /usr/local/bin/add-wg-peers.sh firetv-old:50 nitro:5 anubis:6