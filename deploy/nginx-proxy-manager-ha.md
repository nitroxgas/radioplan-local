# Deploy em LXC + Nginx Proxy Manager do Home Assistant

Guia de publicação segura do **RadioPlan Local** no LXC (ex.: mesmo LXC do MeshMonitor, usando a porta `8765` enquanto o MeshMonitor usa `3001`), exposto na Internet exclusivamente via **Nginx Proxy Manager (NPM)** rodando no Home Assistant em outro IP da LAN (ex.: `192.168.1.11`).

---

## 1. Regra de rede e firewall (NUNCA expor a porta `8765`)

- **NUNCA abra port forward da porta `8765` no roteador.** Apenas `443/TCP` (e `80/TCP` para renovação Let's Encrypt) deve chegar ao Nginx Proxy Manager do Home Assistant.
- No LXC do RadioPlan, restrinja a entrada na porta `8765` via firewall (`ufw` ou `nftables`) apenas ao IP do Home Assistant/NPM e à sua LAN/Tailscale:

```bash
# Exemplo com ufw no LXC do RadioPlan (ajuste os IPs para a sua rede)
sudo ufw allow from 192.168.1.11 to any port 8765 proto tcp comment "NPM Home Assistant"
sudo ufw allow from 100.64.0.0/10 to any port 8765 proto tcp comment "Tailscale"
sudo ufw deny 8765/tcp
```

---

## 2. Instalação do serviço systemd no LXC

1. Copie o arquivo de ambiente de exemplo e ajuste os valores reais:
   ```bash
   sudo cp deploy/radioplan-local.env.example /etc/radioplan-local.env
   sudo chmod 600 /etc/radioplan-local.env
   sudo chown root:radioplan /etc/radioplan-local.env
   ```
2. Preencha especialmente:
   - `RADIOPLAN_AUTH_MODE=multiuser`
   - `RADIOPLAN_COOKIE_SECURE=1` (**obrigatório com HTTPS**)
   - `RADIOPLAN_TRUSTED_PROXIES=127.0.0.1,::1,192.168.1.11` (substitua `192.168.1.11` pelo IP real do Home Assistant/NPM)
   - `RADIOPLAN_ALLOWED_ORIGINS=https://radioplan.seu-dominio.com.br`
3. Instale e ative a unit `deploy/radioplan-local.service`:
   ```bash
   sudo cp deploy/radioplan-local.service /etc/systemd/system/radioplan-local.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now radioplan-local.service
   sudo systemctl status radioplan-local.service
   ```
4. Crie o primeiro administrador acessando a URL HTTPS (tela de bootstrap) ou via CLI no LXC:
   ```bash
   sudo -u radioplan RADIOPLAN_DATA_DIR=/opt/radioplan/data /opt/radioplan/.venv/bin/python -m radioplan.cli create-admin --username admin
   ```

---

## 3. Configuração do Proxy Host no Nginx Proxy Manager (Home Assistant)

No painel do **Nginx Proxy Manager** do Home Assistant → **Hosts → Proxy Hosts → Add Proxy Host**:

1. **Details:**
   - **Domain Names:** `radioplan.seu-dominio.com.br`
   - **Scheme:** `http`
   - **Forward Hostname / IP:** IP do LXC do RadioPlan (ex.: `192.168.1.50`)
   - **Forward Port:** `8765`
   - **Block Common Exploits:** ativado
   - **Websockets Support:** opcional (não obrigatório; o app usa HTTP/REST + polling)
2. **SSL:**
   - **SSL Certificate:** certificado Let's Encrypt válido para o domínio
   - **Force SSL:** **ativado** (obrigatório para `RADIOPLAN_COOKIE_SECURE=1` e HSTS)
   - **HTTP/2 Support:** ativado
   - **HSTS Enabled:** opcional (o próprio RadioPlan já emite `Strict-Transport-Security` quando `RADIOPLAN_COOKIE_SECURE=1` ou `X-Forwarded-Proto: https` confiável)
3. **Advanced → Custom Nginx Configuration:**

```nginx
client_max_body_size 25m;

location / {
    proxy_pass http://$server:$port;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 180s;
    proxy_send_timeout 180s;
    proxy_buffering off;
}
```

> **Importante:** `RADIOPLAN_COOKIE_SECURE=1` faz o navegador enviar o cookie `radioplan_session` **somente** sobre HTTPS. Se você testar por HTTP puro com `RADIOPLAN_COOKIE_SECURE=1`, o login não manterá sessão — mantenha **Force SSL** sempre ativado no NPM.

---

## 4. Backup seguro do SQLite em modo WAL

Nunca copie o arquivo `radioplan.db` com `cp` enquanto o serviço estiver escrevendo (pode corromper o snapshot por causa dos arquivos `-wal`/`-shm`). Use sempre `sqlite3 ... ".backup ..."`:

```bash
# Exemplo de backup diário WAL-safe no LXC
mkdir -p /opt/radioplan/backups
sqlite3 /opt/radioplan/data/radioplan.db ".backup '/opt/radioplan/backups/radioplan_$(date +%F_%H%M).db'"
chmod 600 /opt/radioplan/backups/radioplan_*.db
```

---

## 5. Checklist de auditoria pré-publicação

- [ ] `RADIOPLAN_AUTH_MODE=multiuser` e primeiro administrador criado (bootstrap concluído).
- [ ] `RADIOPLAN_COOKIE_SECURE=1` e **Force SSL** ativado no NPM com certificado válido.
- [ ] `RADIOPLAN_TRUSTED_PROXIES` contém apenas loopback e o IP exato do Home Assistant/NPM.
- [ ] `RADIOPLAN_ALLOWED_ORIGINS` contém exatamente a URL HTTPS pública (sem barra final).
- [ ] Porta `8765` **não** está aberta no roteador e está restrita no firewall do LXC.
- [ ] `/etc/radioplan-local.env` com permissão `0600` e sem credenciais commitadas no Git.
- [ ] Backup WAL-safe (`sqlite3 .backup`) agendado e testado.
- [ ] Abrir o app em janela anônima: confirmar `0` erros no console, `0` violações de CSP, carregamento do mapa OSM e Satélite Esri, login/logout e geração de PDF funcionando.
