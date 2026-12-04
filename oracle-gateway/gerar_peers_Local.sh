#!/bin/sh
set -eu

if [ "$#" -ne 3 ]; then
  echo "Uso: $0 <octeto1> <octeto2> <octeto3>"
  echo "Exemplo: $0 50 51 52"
  exit 1
fi

for OCTETO in "$@"; do
  IP="10.66.66.${OCTETO}"

  iptables -A FORWARD -i wg0 -o eth0 -s "$IP" -d 10.10.10.25 -p udp --dport 53 -j ACCEPT
  iptables -A FORWARD -i wg0 -o eth0 -s "$IP" -d 10.10.10.25 -p tcp --dport 53 -j ACCEPT
  iptables -t nat -A POSTROUTING -o eth0 -s "$IP" -d 10.10.10.25 -j MASQUERADE

  sed -i "/^\[Peer\]/i PostUp = iptables -A FORWARD -i wg0 -o eth0 -s ${IP} -d 10.10.10.25 -p udp --dport 53 -j ACCEPT\nPostUp = iptables -A FORWARD -i wg0 -o eth0 -s ${IP} -d 10.10.10.25 -p tcp --dport 53 -j ACCEPT\nPostUp = iptables -t nat -A POSTROUTING -o eth0 -s ${IP} -d 10.10.10.25 -j MASQUERADE\nPostDown = iptables -D FORWARD -i wg0 -o eth0 -s ${IP} -d 10.10.10.25 -p udp --dport 53 -j ACCEPT\nPostDown = iptables -D FORWARD -i wg0 -o eth0 -s ${IP} -d 10.10.10.25 -p tcp --dport 53 -j ACCEPT\nPostDown = iptables -t nat -D POSTROUTING -o eth0 -s ${IP} -d 10.10.10.25 -j MASQUERADE" /etc/wireguard/wg0.conf

  echo "DNS Technitium liberado e persistido para ${IP}"
done

# chmod +x /usr/local/bin/allow-wg-dns.sh

# /usr/local/bin/allow-wg-dns.sh 50 51 52