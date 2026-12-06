#!/usr/bin/env bash
# DÉSIRÉ DIGITAL PANEL : installation et mise à jour
# Installation : bash <(curl -fsSL https://raw.githubusercontent.com/dcompaore188-cyber/desire-panel/main/install.sh)
# Mise à jour  : ... install.sh --update
set -Eeuo pipefail

RAW="${DESIRE_RAW:-https://raw.githubusercontent.com/dcompaore188-cyber/desire-panel/main}"
DIR=/opt/desire-panel
XC=/usr/local/etc/xray/config.json
NG=/etc/nginx/sites-available/default
TLS=/etc/desire-panel/tls
CERT="$TLS/cert.pem"
KEY="$TLS/key.pem"
FILES="panel.py tools.py protos.py sshmod.py sshbot.py botmenu.py bot.py ui.py domain.py dash.py"
UPDATE=0
[ "${1:-}" = "--update" ] && UPDATE=1
DOMAIN="${DOMAIN:-}"
EMAIL="${EMAIL:-}"

c_ok() { printf '\033[92m✔ %s\033[0m\n' "$*"; }
c_info() { printf '\033[96m➜ %s\033[0m\n' "$*"; }
c_warn() { printf '\033[93m⚠ %s\033[0m\n' "$*"; }
die() { printf '\033[91m✘ %s\033[0m\n' "$*" >&2; exit 1; }
trap 'die "Erreur à la ligne $LINENO : installation interrompue"' ERR

fetch_files() {
  mkdir -p "$DIR"
  chmod 700 "$DIR"
  local tmp f
  tmp=$(mktemp -d)
  for f in $FILES; do
    curl -fsSL --retry 3 --max-time 60 "$RAW/$f" -o "$tmp/$f" || die "Téléchargement impossible : $f (dépôt public ? connexion ?)"
    [ -s "$tmp/$f" ] || die "Fichier vide : $f"
  done
  (cd "$tmp" && python3 -m py_compile $FILES) || die "Erreur de syntaxe dans les fichiers téléchargés"
  for f in $FILES; do install -m 700 "$tmp/$f" "$DIR/$f"; done
  rm -rf "$tmp"
  if [ ! -f /proc/net/if_inet6 ]; then
    sed -i 's/listen \[::\]:443 ssl http2;/listen 443 ssl http2;/' "$DIR/protos.py"
  fi
  c_ok "Fichiers du panel installés dans $DIR"
}

install_xray() {
  if command -v xray >/dev/null 2>&1; then
    c_ok "Xray déjà installé : $(xray version | head -1)"
    return
  fi
  c_info "Installation de Xray"
  if [ -n "${XRAY_ZIP:-}" ] && [ -f "$XRAY_ZIP" ]; then
    local t
    t=$(mktemp -d)
    unzip -q "$XRAY_ZIP" -d "$t"
    install -m 755 "$t/xray" /usr/local/bin/xray
    mkdir -p /usr/local/share/xray /usr/local/etc/xray
    cp "$t"/geo*.dat /usr/local/share/xray/ 2>/dev/null || true
    cat > /etc/systemd/system/xray.service << 'XUNIT'
[Unit]
Description=Xray Service
After=network.target nss-lookup.target

[Service]
User=nobody
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_BIND_SERVICE
AmbientCapabilities=CAP_NET_ADMIN CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ExecStart=/usr/local/bin/xray run -config /usr/local/etc/xray/config.json
Restart=on-failure
RestartPreventExitStatus=23
LimitNOFILE=1000000

[Install]
WantedBy=multi-user.target
XUNIT
    systemctl daemon-reload
    rm -rf "$t"
  else
    bash -c "$(curl -fsSL https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install \
      || die "Installation de Xray impossible (VPS en IPv6 seulement ? github.com est injoignable). Télécharge Xray-linux-64.zip sur un autre appareil, copie-le sur le VPS, puis relance avec XRAY_ZIP=/chemin/Xray-linux-64.zip"
  fi
  command -v xray >/dev/null 2>&1 || die "Xray introuvable après l installation"
}

write_xray_config() {
  mkdir -p /usr/local/etc/xray
  if [ -f "$XC" ] && grep -q "desire-vless-ws-443" "$XC"; then
    c_ok "Config Xray du panel déjà présente"
    return
  fi
  if [ -s "$XC" ] && [ "${FORCE:-0}" != "1" ]; then
    die "Xray a déjà une configuration ($XC). Pour la remplacer (sauvegarde faite) : FORCE=1 bash install.sh"
  fi
  [ -f "$XC" ] && cp -a "$XC" "$XC.avant-desire.$(date +%s)"
  python3 - "$XC" << 'PYX'
import json, secrets, sys, uuid
ws = "/" + secrets.token_hex(6)
svc = "g" + secrets.token_hex(6)
cfg = {"log": {"loglevel": "warning"},
       "inbounds": [
           {"tag": "desire-vless-ws-443", "listen": "127.0.0.1", "port": 10000, "protocol": "vless",
            "settings": {"clients": [{"id": str(uuid.uuid4()), "email": "base@desire-base"}], "decryption": "none"},
            "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": ws}}},
           {"tag": "desire-vless-grpc-443", "listen": "127.0.0.1", "port": 10001, "protocol": "vless",
            "settings": {"clients": [{"id": str(uuid.uuid4()), "email": "base@desire-base"}], "decryption": "none"},
            "streamSettings": {"network": "grpc", "security": "none", "grpcSettings": {"serviceName": svc}}}],
       "outbounds": [{"protocol": "freedom", "tag": "direct"}]}
json.dump(cfg, open(sys.argv[1], "w"), indent=2)
PYX
  chmod 644 "$XC"
  xray run -test -config "$XC" 2>&1 | grep -q "Configuration OK" || die "Config Xray invalide"
  c_ok "Config Xray créée (VLESS WebSocket et gRPC)"
}

write_nginx() {
  local l443="listen 443 ssl http2;" l80=""
  if [ -f /proc/net/if_inet6 ]; then
    l443="listen [::]:443 ssl http2;"
    l80="    listen [::]:80 default_server;"
  fi
  cat > "$NG" << 'NGX'
# desire-panel-managed
server {
    listen 80 default_server;
@@L6_80@@
    server_name _;
    location ^~ /.well-known/acme-challenge/ { root /var/www/certbot; default_type "text/plain"; }
    location / { return 404; }
}

server {
    @@LISTEN443@@
    server_name @@DOMAIN@@;
    ssl_certificate @@CERT@@;
    ssl_certificate_key @@KEY@@;
    ssl_protocols TLSv1.2 TLSv1.3;
    location ^~ /.well-known/acme-challenge/ { root /var/www/certbot; default_type "text/plain"; }
    location ^~ @@WSPATH@@ {
        proxy_pass http://127.0.0.1:10000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }
    location ^~ /@@SVC@@/ {
        grpc_pass grpc://127.0.0.1:10001;
        grpc_read_timeout 1h;
        grpc_send_timeout 1h;
        client_body_timeout 1h;
        client_max_body_size 0;
    }
    location / { return 404; }
}
NGX
  sed -i "s|@@LISTEN443@@|$l443|; s|@@DOMAIN@@|$DOMAIN|g; s|@@CERT@@|$CERT|; s|@@KEY@@|$KEY|; s|@@WSPATH@@|$WSPATH|; s|@@SVC@@|$SVC|" "$NG"
  if [ -n "$l80" ]; then sed -i "s|@@L6_80@@|$l80|" "$NG"; else sed -i '/@@L6_80@@/d' "$NG"; fi
  ln -sf "$NG" /etc/nginx/sites-enabled/default
  nginx -t >/dev/null 2>&1 || { nginx -t; die "Config Nginx invalide"; }
}

get_cert() {
  local LE="/etc/letsencrypt/live/$DOMAIN" em="--register-unsafely-without-email"
  if [ ! -f "$LE/fullchain.pem" ]; then
    c_info "Demande du certificat Let's Encrypt pour $DOMAIN"
    [ -n "$EMAIL" ] && em="-m $EMAIL"
    certbot certonly --webroot -w /var/www/certbot -d "$DOMAIN" --non-interactive --agree-tos $em --deploy-hook "systemctl reload nginx" >/tmp/certbot-desire.log 2>&1 || true
  fi
  if [ -f "$LE/fullchain.pem" ]; then
    sed -i "s|^\(\s*ssl_certificate \).*|\1$LE/fullchain.pem;|; s|^\(\s*ssl_certificate_key \).*|\1$LE/privkey.pem;|" "$NG"
    nginx -t >/dev/null 2>&1 && systemctl reload nginx
    c_ok "Certificat Let's Encrypt actif"
  else
    c_warn "Certificat Let's Encrypt refusé (DNS pas encore prêt ?). Un certificat auto-signé est en place : mets Cloudflare en SSL Full (pas strict), puis relance ce script plus tard pour obtenir le vrai certificat."
  fi
}

write_units() {
  cat > /etc/systemd/system/desire-panel-sync.service << 'U1'
[Unit]
Description=Synchronisation des comptes du panel (expiration)

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /opt/desire-panel/panel.py --sync
U1
  cat > /etc/systemd/system/desire-panel-sync.timer << 'U2'
[Unit]
Description=Synchronisation horaire des comptes du panel

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
U2
  cat > /etc/systemd/system/desire-panel-collect.service << 'U3'
[Unit]
Description=Collecte de la consommation du panel

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /opt/desire-panel/panel.py --collect
U3
  cat > /etc/systemd/system/desire-panel-collect.timer << 'U4'
[Unit]
Description=Collecte de la consommation toutes les 2 minutes

[Timer]
OnCalendar=*:0/2
AccuracySec=10s

[Install]
WantedBy=timers.target
U4
  cat > /etc/systemd/system/desire-panel-bot.service << 'U5'
[Unit]
Description=Bot Telegram du panel DESIRE DIGITAL
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/opt/desire-panel
ExecStart=/usr/bin/python3 /opt/desire-panel/bot.py
Restart=always
RestartSec=5
MemoryMax=120M

[Install]
WantedBy=multi-user.target
U5
  systemctl daemon-reload
}

# ---------------- déroulement ----------------
[ "$(id -u)" -eq 0 ] || die "Lance ce script en root"
command -v apt-get >/dev/null 2>&1 || die "Ubuntu ou Debian requis (apt-get introuvable)"
command -v systemctl >/dev/null 2>&1 || die "systemd requis"
[ "$(uname -m)" = "x86_64" ] || c_warn "Architecture $(uname -m) : l installation automatique de Xray est prévue pour x86_64"

if [ "$UPDATE" -eq 1 ]; then
  [ -f "$DIR/panel.py" ] || die "Panel non installé : lance d abord l installation complète"
  mkdir -p /root/backup-xray
  tar czf "/root/backup-xray/panel-code-$(date +%Y%m%d-%H%M%S).tgz" -C "$DIR" $FILES
  fetch_files
  systemctl is-active --quiet desire-panel-bot && systemctl restart desire-panel-bot || true
  c_ok "Mise à jour terminée (comptes et réglages conservés)"
  exit 0
fi

c_info "Installation des paquets"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 nginx certbot iptables curl unzip ca-certificates openssl iproute2 >/dev/null

if [ -z "$DOMAIN" ]; then read -rp "Domaine du panel (ex. mon-domaine.com) : " DOMAIN </dev/tty; fi
DOMAIN=$(printf '%s' "$DOMAIN" | tr 'A-Z' 'a-z' | tr -d ' ')
printf '%s' "$DOMAIN" | grep -Eq '^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$' && printf '%s' "$DOMAIN" | grep -q '\.' || die "Domaine invalide"
if [ -z "$EMAIL" ]; then read -rp "E-mail pour le certificat (Entrée = sans e-mail) : " EMAIL </dev/tty || true; fi

if [ -f "$NG" ] && ! grep -q "desire-panel-managed" "$NG" && ! grep -q "Default server configuration" "$NG" && [ "${FORCE:-0}" != "1" ]; then
  die "Nginx a déjà une configuration personnalisée ($NG). Pour la remplacer (sauvegarde faite) : FORCE=1 bash install.sh"
fi

install_xray
write_xray_config
WSPATH=$(python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); print([i for i in c["inbounds"] if i.get("tag")=="desire-vless-ws-443"][0]["streamSettings"]["wsSettings"]["path"])' "$XC")
SVC=$(python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); print([i for i in c["inbounds"] if i.get("tag")=="desire-vless-grpc-443"][0]["streamSettings"]["grpcSettings"]["serviceName"])' "$XC")

mkdir -p "$TLS" /var/www/certbot
chmod 700 "$TLS"
[ -f "$CERT" ] || openssl req -x509 -nodes -newkey rsa:2048 -days 3650 -keyout "$KEY" -out "$CERT" -subj "/CN=$DOMAIN" >/dev/null 2>&1
chmod 600 "$KEY"

if [ -f "$NG" ] && grep -q "desire-panel-managed" "$NG"; then
  c_ok "Config Nginx du panel déjà présente (conservée)"
else
  [ -f "$NG" ] && cp -a "$NG" "$NG.avant-desire.$(date +%s)"
  write_nginx
  c_ok "Config Nginx écrite"
fi

systemctl enable --now xray >/dev/null 2>&1
systemctl enable nginx >/dev/null 2>&1
systemctl restart nginx
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  c_ok "Ports 80 et 443 ouverts (ufw)"
fi

fetch_files
printf '#!/bin/bash\nexport PYTHONIOENCODING=utf-8\nexec python3 /opt/desire-panel/panel.py "$@"\n' > /usr/local/bin/AMD
chmod +x /usr/local/bin/AMD
ln -sf /usr/local/bin/AMD /usr/local/bin/amd
if [ ! -f "$DIR/config.json" ]; then
  python3 - "$DIR/config.json" "$DOMAIN" << 'PYC'
import json, os, sys
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump({"domain": sys.argv[2], "title": "D É S I R É   D I G I T A L"}, f, ensure_ascii=False, indent=2)
PYC
fi
write_units
systemctl enable --now desire-panel-sync.timer desire-panel-collect.timer >/dev/null 2>&1
c_ok "Commandes AMD et amd, minuteurs d expiration et de collecte actifs"

get_cert

( cd "$DIR" && python3 -c 'import sys; sys.path.insert(0, "."); import panel as P, protos as X; ok, m = X.ensure_stats(P); print("Statistiques Xray :", "OK" if ok else "ECHEC (" + m + ")")' ) || c_warn "Statistiques Xray non activées (réessaie plus tard depuis le panel)"

echo
c_info "Vérifications"
printf 'Xray : %s | Nginx : %s\n' "$(systemctl is-active xray)" "$(systemctl is-active nginx)"
nginx -t 2>&1 | tail -1
WS=$(curl -sk -o /dev/null -w '%{http_code}' -m 4 --http1.1 --connect-to "$DOMAIN:443:localhost:443" -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: x3JJHMbDL1EzLkh9GBhXDw==' "https://$DOMAIN$WSPATH" 2>/dev/null || true)
printf 'WebSocket local : HTTP %s (101 attendu)\n' "${WS:-000}"

echo
c_ok "INSTALLATION TERMINÉE"
cat << 'FIN'

 faire maintenant :
 1. Cloudflare : enregistrement DNS du domaine vers l IP du serveur (nuage orange)
 2. Cloudflare > SSL/TLS : mode Full
 3. Cloudflare > Réseau : activer gRPC
 4. Lancer le panel : AMD   (puis menu 12 pour le bot Telegram)
 Mise à jour du code : relance ce script avec --update
FIN
