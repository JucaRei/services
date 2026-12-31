# Autenticação Centralizada — Pocket ID v3 + Tinyauth v5

Stack dedicada rodando na LXC **`auth`** (`10.10.10.22`, Alpine ARM64, `320 MiB` RAM) no **NanoPi R3S**, no mesmo plano de disponibilidade do gateway (`harden` Caddy + `dns01` + `vpn` + `netutils`).

- **Pocket ID (Passkeys / OIDC):** `https://id.jucalab.duckdns.org` (LAN Split DNS + WAN via OCI Nginx / Rathole `:8101` — usa o wildcard Let's Encrypt válido para Passkeys/WebAuthn funcionarem em celulares e navegadores).
- **Tinyauth (Forward Auth no Caddy):** `https://auth.home.lan` (somente LAN, `forward_auth 10.10.10.22:3000/api/auth/caddy`).

---

## Serviços protegidos via Tinyauth (`forward_auth`)

- `https://czkawka.home.lan` *(executado **antes** do Sablier em bloco `route`, impedindo que não-autenticados acordem o container)*
- `https://wtlan.home.lan` / `https://watchyourlan.home.lan`
- `https://droppedneedle.home.lan`
- `https://emulatorjs.home.lan`

---

## Ativação do Passkey + OIDC (2 minutos no navegador)

1. Acesse **`https://id.jucalab.duckdns.org/setup`** e cadastre sua conta admin + **Passkey** (biometria/chave do celular, PC ou Bitwarden).
2. No Pocket ID, vá em **Administration → OIDC Clients → Add OIDC Client**:
   - **Name:** `Tinyauth`
   - **Callback URLs:** `https://auth.home.lan/api/oauth/callback/pocketid`
3. Copie `Client ID` e `Client Secret` para `/home/juca/workspace/auth/.env` na LXC `auth` (descomentando o bloco `TINYAUTH_OAUTH_PROVIDERS_POCKETID_*` e opcionalmente definindo `TINYAUTH_OAUTH_AUTOREDIRECT=pocketid` + `TINYAUTH_OAUTH_WHITELIST`) e recrie o Tinyauth:
   ```bash
   ssh root@10.10.10.1 'lxc-attach -n auth -- sh -c "cd /home/juca/workspace/auth && docker compose up -d tinyauth"'
   ```
4. *(Opcional futuro)* Crie também clientes OIDC no Pocket ID para **Forgejo**, **Beszel**, **FileBrowser Quantum** e **Proxmox** para login único com Passkey.
