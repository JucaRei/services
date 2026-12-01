# Attic — Self-Hosted Nix Binary Cache

Stack Docker Compose do **Attic** (`ghcr.io/zhaofengli/attic`) com **PostgreSQL 17** e armazenamento local para servir como Binary Cache privado do NixOS / Nix.

## Estrutura

```text
attic/
├── docker-compose.yaml   # Attic server + PostgreSQL 17
├── server.toml.example   # Template de configuração do servidor
├── .env.example          # Template de variáveis de ambiente e segredos
├── README.md             # Este guia
└── data/                 # Dados persistentes (ignorado no Git)
    ├── postgres/         # Banco de metadados
    └── storage/          # Chunks e arquivos NAR comprimidos (zstd)
```

---

## 1. Configuração Inicial

Dentro da pasta `attic/`:

1. **Crie o `.env` e gere a chave RS256:**
   ```bash
   cp .env.example .env
   openssl genrsa -traditional 4096 | base64 -w0
   ```
   Cole a string gerada em `ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64` e defina uma `POSTGRES_PASSWORD` forte no `.env`.

2. **Crie o `server.toml`:**
   ```bash
   cp server.toml.example server.toml
   ```
   Edite `server.toml` substituindo `<POSTGRES_PASSWORD>` pela mesma senha definida no `.env`.

3. **Suba os containers:**
   ```bash
   docker compose up -d
   ```

---

## 2. Criar Token Admin e Configurar o Cliente

1. **Gerar um token de administrador no servidor:**
   ```bash
   docker compose exec attic atticadm -f /etc/attic/server.toml make-token \
     --sub "admin" \
     --validity "10y" \
     --pull "*" \
     --push "*" \
     --create-cache "*" \
     --configure-cache "*"
   ```

2. **Fazer login no cliente Nix (seu PC/servidor):**
   ```bash
   attic login homelab http://<IP_DO_SERVIDOR>:8080 <TOKEN_GERADO>
   ```

3. **Criar um cache (ex: `homelab`):**
   ```bash
   attic cache create homelab
   attic cache info homelab
   ```
   O comando `attic cache info homelab` exibirá a **Public Key** (`homelab:...`) e a URL do cache para configurar no NixOS.

---

## 3. Usar no NixOS (`configuration.nix` ou `flake.nix`)

Adicione o cache como substituter no seu NixOS:

```nix
nix.settings = {
  extra-substituters = [ "http://<IP_DO_SERVIDOR>:8080/homelab" ];
  extra-trusted-public-keys = [ "homelab:<PUBLIC_KEY_DO_CACHE>" ];
};
```

Para enviar pacotes/builds manualmente para o cache:
```bash
attic push homelab /nix/store/...
# Ou enviar todo o build do sistema:
attic push homelab /run/current-system
```
