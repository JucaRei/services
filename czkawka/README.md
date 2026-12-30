# Czkawka Web — Buscador de Duplicados e Faxina dos 7 HDs (Rust)

Ferramenta 100% gratuita e open-source em **Rust** (`jlesage/czkawka:v26.12.2`) rodando no Proxmox **CT `140` (`share`, `10.10.10.140`)** com acesso `rw` a todos os **7 HDs** sob `/storage`, plus pasta dedicada `/storage/_quarentena` (`/mnt/hd320G/.czkawka-quarentena`) para mover arquivos antes de apagar definitivamente.

- **Web UI (somente LAN):** `https://czkawka.home.lan` (ou `http://10.10.10.140:5800`, tema escuro `DARK_MODE=1`)
- **Scale-to-Zero:** gerenciado pelo Sablier do CT `140` (`http://10.10.10.140:10000`, grupo `czkawka`, sessão `30m`, tema escuro `ghost`, acorda em ~3–5s).
- **Proteção anti-stop durante scans:** `czkawka-sablier-keepalive.timer` (a cada `2 min`) renova a sessão no Sablier enquanto houver aba aberta (WebSocket na `:5800`) ou scan ativo (`CPU > 10%`); ao fechar a aba sem scan ativo, hiberna automaticamente após `30m`.

## Recursos disponíveis (100% grátis)
- **Duplicate Files:** duplicados exatos (tamanho → pré-hash → hash completo com cache em `/config`).
- **Similar Images / Similar Videos / Same Music:** detecta mídia parecida mesmo em qualidades/resoluções diferentes.
- **Big Files / Empty Folders / Empty Files / Temporary Files / Broken Files.**
- **Ações na UI:** apagar, mover para `/storage/_quarentena`, criar hardlink/symlink e seleção automática por regra (mais novo, mais antigo, pasta de referência).
