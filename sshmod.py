import datetime, grp, json, os, pwd, re, secrets, string, subprocess, time, uuid
import protos as X
import tools as T

GROUP = "desiressh"
DROPIN = "/etc/ssh/sshd_config.d/desire-panel.conf"
FW = "/opt/desire-panel/fw.sh"
FWSVC = "/etc/systemd/system/desire-panel-fw.service"
SSH_PORT = 10005
SSH_TAG = "desire-ssh-ws-443"
NAME = re.compile(r"[a-z][a-z0-9_-]{2,15}")
X.PORT["ssh"] = SSH_PORT

DROP_TXT = ("# Géré par le panel DESIRE DIGITAL\n"
            "Match Group " + GROUP + "\n"
            "    X11Forwarding no\n"
            "    AllowAgentForwarding no\n"
            "    PermitTunnel no\n"
            "    ClientAliveInterval 30\n"
            "    ClientAliveCountMax 3\n")

FW_SH = """#!/bin/bash
G=$(getent group desiressh | cut -d: -f3)
[ -z "$G" ] && exit 0
for T in iptables ip6tables; do
  $T -N DESIRE_SSH 2>/dev/null || $T -F DESIRE_SSH
  $T -A DESIRE_SSH -o lo -p udp --dport 53 -j RETURN
  $T -A DESIRE_SSH -o lo -p tcp --dport 53 -j RETURN
  $T -A DESIRE_SSH -o lo -j REJECT
  for PT in 25 465 587; do $T -A DESIRE_SSH -p tcp --dport $PT -j REJECT; done
  $T -C OUTPUT -m owner --gid-owner $G -j DESIRE_SSH 2>/dev/null || $T -I OUTPUT -m owner --gid-owner $G -j DESIRE_SSH
done
iptables -C OUTPUT -m owner --gid-owner $G -j DESIRE_SSH 2>/dev/null && ip6tables -C OUTPUT -m owner --gid-owner $G -j DESIRE_SSH 2>/dev/null
"""

FW_UNIT = """[Unit]
Description=Pare-feu des comptes SSH du panel
After=network.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/opt/desire-panel/fw.sh

[Install]
WantedBy=multi-user.target
"""


def sh(cmd, inp=None, t=30):
    try:
        r = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=t)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)


def gid():
    try:
        return grp.getgrnam(GROUP).gr_gid
    except KeyError:
        return None


def sys_users():
    g = gid()
    return [p.pw_name for p in pwd.getpwall() if p.pw_gid == g] if g is not None else []


def gen_pw():
    a = string.ascii_letters + string.digits
    return "".join(secrets.choice(a) for _ in range(10))


def exp_date(u):
    e = u.get("expires")
    return (datetime.date.fromisoformat(e) + datetime.timedelta(days=1)).isoformat() if e else "-1"


def sys_create(u):
    rc, o = sh(["useradd", "-M", "-N", "-g", GROUP, "-s", "/usr/sbin/nologin", "-c", "desire-panel", u["name"]])
    if rc:
        return False, "useradd : " + o[:60]
    rc, o = sh(["chpasswd"], inp=u["name"] + ":" + u["pw"] + "\n")
    if rc:
        sh(["userdel", u["name"]])
        return False, "mot de passe : " + o[:60]
    sh(["chage", "-E", exp_date(u), u["name"]])
    return True, ""


def sys_delete(name):
    try:
        pw = pwd.getpwnam(name)
    except KeyError:
        return
    if pw.pw_gecos != "desire-panel" or pw.pw_gid != gid():
        return
    sh(["pkill", "-KILL", "-u", name])
    sh(["userdel", name])


def ensure_infra(P):
    notes = []
    rc, o = sh(["groupadd", "-f", GROUP])
    if rc:
        return False, "Groupe impossible : " + o[:60], notes
    if not os.path.exists(DROPIN):
        open(DROPIN, "w").write(DROP_TXT)
        rc, o = sh(["sshd", "-t"])
        if rc:
            os.remove(DROPIN)
            return False, "Config sshd refusée : retirée, rien n'a changé", notes
    open(FW, "w").write(FW_SH)
    os.chmod(FW, 0o700)
    if not os.path.exists(FWSVC):
        open(FWSVC, "w").write(FW_UNIT)
        sh(["systemctl", "daemon-reload"])
        sh(["systemctl", "enable", "desire-panel-fw.service"])
    rc, o = sh([FW])
    notes.append("pare-feu actif" if rc == 0 else "pare-feu indisponible (" + (o.splitlines()[-1][:50] if o else "?") + ")")
    try:
        cfg = json.load(open(P.XC))
    except Exception:
        return False, "Lecture de la config Xray impossible", notes
    path = X.paths(P)["ssh"]
    if not any(ib.get("tag") == SSH_TAG for ib in cfg.get("inbounds", [])):
        ib = {"tag": SSH_TAG, "listen": "127.0.0.1", "port": SSH_PORT, "protocol": "dokodemo-door",
              "settings": {"address": "127.0.0.1", "port": 22, "network": "tcp"},
              "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": path}}}
        ok, m = X.apply(P, lambda c: c.setdefault("inbounds", []).append(ib))
        if not ok:
            return False, m, notes
    ok, m = X.ensure_nginx(P, "ssh", path)
    if not ok:
        return False, m, notes
    return True, "", notes



def create(P, name, days, limit=None, hours=None):
    if not NAME.fullmatch(name):
        return False, "Nom invalide (3 à 16 : minuscules, chiffres, - _)", None
    if any(u["name"].lower() == name for u in P.db_load()["users"]):
        return False, "Ce nom existe déjà", None
    try:
        pwd.getpwnam(name)
        return False, "Ce nom existe déjà sur le système", None
    except KeyError:
        pass
    ok, m, _ = ensure_infra(P)
    if not ok:
        return False, m, None
    u = {"name": name, "proto": "ssh", "pw": gen_pw(), "created": P.today().isoformat(),
         "blocked": False, "limit": limit or int(P.load_cfg().get("ssh_limit", 2))}
    if hours:
        u["exp_ts"] = time.time() + hours * 3600
        u["expires"] = (datetime.datetime.now() + datetime.timedelta(hours=hours)).date().isoformat()
    elif days:
        u["expires"] = (P.today() + datetime.timedelta(days=days)).isoformat()
    else:
        u["expires"] = None
    ok, m = sys_create(u)
    if not ok:
        return False, m, None
    d = P.db_load()
    d["users"].append(u)
    P.db_save(d)
    return True, "Compte créé", u


def extend(P, name, days):
    d = P.db_load()
    for x in d["users"]:
        if x["proto"] == "ssh" and x["name"] == name:
            e = x.get("expires")
            base = max(P.today(), datetime.date.fromisoformat(e)) if e else P.today()
            x["expires"] = (base + datetime.timedelta(days=days)).isoformat()
            x.pop("exp_ts", None)
            sh(["chage", "-E", exp_date(x), name])
            if not x.get("blocked"):
                sh(["usermod", "-U", name])
            P.db_save(d)
            return True, "Compte prolongé"
    return False, "Compte introuvable"


def toggle(P, name):
    d = P.db_load()
    for x in d["users"]:
        if x["proto"] == "ssh" and x["name"] == name:
            x["blocked"] = not x.get("blocked", False)
            if x["blocked"]:
                sh(["usermod", "-L", name])
                sh(["pkill", "-KILL", "-u", name])
            else:
                sh(["usermod", "-U", name])
            P.db_save(d)
            return True, "Compte " + ("verrouillé" if x["blocked"] else "déverrouillé")
    return False, "Compte introuvable"


def delete(P, name):
    sys_delete(name)
    d = P.db_load()
    d["users"] = [x for x in d["users"] if not (x["proto"] == "ssh" and x["name"] == name)]
    P.db_save(d)
    return True, "Compte supprimé"


def make_test(P, proto):
    name = "test-" + secrets.token_hex(2)
    if proto == "ssh":
        return create(P, name, 0, hours=24)
    u = {"name": name, "proto": proto, "created": P.today().isoformat(), "blocked": False,
         "exp_ts": time.time() + 86400,
         "expires": (datetime.datetime.now() + datetime.timedelta(days=1)).date().isoformat()}
    if proto in ("vless", "vmess"):
        u["uuid"] = str(uuid.uuid4())
    else:
        u["pw"] = secrets.token_urlsafe(12)
    ok, m = X.change(P, proto, lambda d: d["users"].append(u))
    return ok, m, u


def sessions():
    out = {}
    rc, o = sh(["ps", "-eo", "pid=,etimes=,args="])
    for ln in o.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+sshd: (\S+) \[priv\]", ln)
        if m:
            out.setdefault(m.group(3), []).append((int(m.group(2)), int(m.group(1))))
    return out


def purge_tests(P):
    d = P.db_load()
    now = time.time()
    gone = [u for u in d["users"] if u.get("exp_ts") and now > u["exp_ts"]]
    if not gone:
        return
    for u in gone:
        if u["proto"] == "ssh":
            sys_delete(u["name"])
    d["users"] = [u for u in d["users"] if u not in gone]
    P.db_save(d)


def reconcile(P):
    try:
        d = json.load(open(P.DB))
    except Exception:
        return
    names = {u["name"] for u in d.get("users", []) if u["proto"] == "ssh"}
    for n in sys_users():
        if n not in names:
            sys_delete(n)


def enforce(P):
    purge_tests(P)
    users = {u["name"]: u for u in P.db_load()["users"] if u["proto"] == "ssh"}
    for n, ss in sessions().items():
        u = users.get(n)
        if not u:
            continue
        if P.status(u) != "actif":
            for et, pid in ss:
                sh(["kill", str(pid)])
            continue
        ss.sort(reverse=True)
        for et, pid in ss[int(u.get("limit", 2)):]:
            sh(["kill", str(pid)])



# ---------- menus du panel ----------
def host_info(P, u):
    dom = P.load_cfg()["domain"]
    path = X.paths(P)["ssh"]
    pay = "GET " + path + " HTTP/1.1[crlf]Host: " + dom + "[crlf]Upgrade: websocket[crlf]Connection: Upgrade[crlf][crlf]"
    return [("Hôte", dom), ("Port", "443 (TLS, SNI " + dom + ")"), ("WebSocket", path),
            ("Utilisateur", u["name"]), ("Mot de passe", u["pw"]),
            ("Connexions max", str(u.get("limit", 2))), ("Payload", pay)]


def show_creds(P, w, u, title):
    if u["proto"] != "ssh":
        X.show_links(P, w, u, title)
        return
    lines = [f"👤 {P.WH}{u['name']}{P.X} · {P.st_color(P.status(u))}{P.status(u)}{P.X} · {P.dl(u)}",
             f"{P.DM}Ne partage ces infos qu'avec la personne concernée.{P.X}"]
    out = P.box(title, lines, w, P.BL)
    for k, v in host_info(P, u):
        out += ["", P.OR + k + " :" + P.X, v]
    P.show(out)
    print()
    P.pause()


def s_create(w, P):
    name = P.ask("Nom (minuscules) : ").lower()
    dd = str(P.load_cfg().get("default_days", 30))
    r = P.ask(f"Durée en jours (0 = illimité) [{dd}] : ") or dd
    if not r.isdigit():
        return P.RD + "Durée invalide" + P.X
    dlim = str(P.load_cfg().get("ssh_limit", 2))
    lm = P.ask(f"Connexions simultanées max [{dlim}] : ") or dlim
    if not lm.isdigit() or not 1 <= int(lm) <= 20:
        return P.RD + "Limite invalide" + P.X
    print(P.DM + "Création (quelques secondes la première fois)..." + P.X)
    ok, m, u = create(P, name, int(r), limit=int(lm))
    if not ok:
        return P.res(False, m)
    show_creds(P, w, u, "✅ Compte SSH créé")
    return P.res(True, m)


def s_extend(w, P):
    u = X.pick(w, P, "ssh", "⏳ PROLONGER")
    if not u:
        return ""
    r = P.ask("Jours à ajouter : ")
    if not r.isdigit() or int(r) == 0:
        return P.RD + "Durée invalide" + P.X
    return P.res(*extend(P, u["name"], int(r)))


def s_delete(w, P):
    u = X.pick(w, P, "ssh", "❌ SUPPRIMER")
    if not u:
        return ""
    if P.ask(f"Supprimer {u['name']} ? (oui/non) : ").lower() not in ("oui", "o"):
        return P.DM + "Annulé" + P.X
    return P.res(*delete(P, u["name"]))


def s_toggle(w, P):
    u = X.pick(w, P, "ssh", "🔒 VERROUILLER / DÉVERROUILLER")
    return P.res(*toggle(P, u["name"])) if u else ""


def s_info(w, P):
    u = X.pick(w, P, "ssh", "🔑 INFOS DE CONNEXION")
    if u:
        show_creds(P, w, u, "🔑 Infos de connexion")
    return ""


def s_online(w, P):
    names = {u["name"] for u in X.plist(P, "ssh")}
    ls = [f"{n[:16]:<16} {len(v)} connexion(s)" for n, v in sorted(sessions().items()) if n in names]
    P.show(P.box("🟢 CONNEXIONS SSH", ls or [P.DM + "Aucune connexion en cours" + P.X], w, P.BL))
    print()
    P.pause()
    return ""


def ssh_menu(w, P):
    acts = {"1": s_create, "3": s_extend, "4": s_delete, "5": s_toggle, "6": s_info, "7": s_online}
    msg = ""
    while True:
        us = X.plist(P, "ssh")
        act = sum(1 for u in us if P.status(u) == "actif")
        lines = [f"👥 {P.GR}{len(us)}{P.X} compte(s) · {P.GR}{act}{P.X} actif(s)", "",
                 f"{P.NU}[01]{P.X} ➕ Créer un compte",
                 f"{P.NU}[02]{P.X} 📋 Lister les comptes",
                 f"{P.NU}[03]{P.X} ⏳ Prolonger la durée",
                 f"{P.NU}[04]{P.X} ❌ Supprimer",
                 f"{P.NU}[05]{P.X} 🔒 Verrouiller / déverrouiller",
                 f"{P.NU}[06]{P.X} 🔑 Infos de connexion",
                 f"{P.NU}[07]{P.X} 🟢 Connexions en cours",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🔒 SSH", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        c = P.ask("Choix > ").lstrip("0") or "0"
        if c == "0":
            return
        if c == "2":
            msg = X.lst(w, P, "ssh")
        elif c in acts:
            msg = acts[c](w, P)
        else:
            msg = P.RD + "Choix invalide" + P.X


def test_menu(w, P):
    opts = {"1": "vless", "2": "vmess", "3": "trojan", "4": "ss", "5": "ssh"}
    msg = ""
    while True:
        lines = ["Compte d'essai valable 24 h.", "",
                 f"{P.NU}[01]{P.X} 🔵 VLESS", f"{P.NU}[02]{P.X} 🟣 VMess",
                 f"{P.NU}[03]{P.X} 🟠 Trojan", f"{P.NU}[04]{P.X} 🟢 Shadowsocks",
                 f"{P.NU}[05]{P.X} 🔒 SSH", f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🎁 COMPTE TEST 24H", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        c = P.ask("Choix > ").lstrip("0") or "0"
        if c == "0":
            return
        if c in opts:
            print(P.DM + "Création (quelques secondes)..." + P.X)
            ok, m, u = make_test(P, opts[c])
            if ok:
                show_creds(P, w, u, "🎁 Compte test (24 h)")
            msg = P.res(ok, m if not ok else "Compte test créé : il sera supprimé dans 24 h")
        else:
            msg = P.RD + "Choix invalide" + P.X


def run(n, w, P):
    if n == 5:
        ssh_menu(w, P)
    else:
        test_menu(w, P)



# ---------- v2 : carte, quota, clé publique ----------
USG = "/opt/desire-panel/ssh_usage.json"


def bf(s):
    o = ""
    for c in s:
        if "A" <= c <= "Z":
            o += chr(0x1D5D4 + ord(c) - 65)
        elif "a" <= c <= "z":
            o += chr(0x1D5EE + ord(c) - 97)
        elif "0" <= c <= "9":
            o += chr(0x1D7EC + ord(c) - 48)
        else:
            o += c
    return o


def hostkey():
    for k in ("ed25519", "ecdsa", "rsa"):
        f = "/etc/ssh/ssh_host_" + k + "_key.pub"
        if os.path.exists(f):
            rc, o = sh(["ssh-keygen", "-lf", f])
            m = re.search(r"(SHA256:\S+)", o)
            if rc == 0 and m:
                return m.group(1)
    return "indisponible"


def fdate(s):
    try:
        return datetime.date.fromisoformat(s).strftime("%d-%m-%Y")
    except Exception:
        return "Illimité"


def usage_all():
    try:
        return json.load(open(USG))
    except Exception:
        return {}


def usave(st):
    tmp = USG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(st, f)
    os.replace(tmp, USG)


def used_bytes(name):
    return int(usage_all().get("used", {}).get(name, 0))


def reset_used(name):
    st = usage_all()
    st.setdefault("used", {})[name] = 0
    usave(st)


def card(P, u):
    dom = P.load_cfg()["domain"]
    path = X.paths(P)["ssh"]
    q = u.get("quota_gb") or 0
    pay = "GET " + path + " HTTP/1.1[crlf]Host: " + dom + "[crlf]Upgrade: websocket[crlf]Connection: Upgrade[crlf][crlf]"
    if u.get("exp_ts"):
        ex = time.strftime("%d-%m-%Y %H:%M", time.localtime(u["exp_ts"]))
    else:
        ex = fdate(u.get("expires"))
    L = [bf("ACCOUNT SSH") + " ║▌║▌║█", "=" * 34,
         "👤 Username  : " + u["name"],
         "🔑 Password  : " + u["pw"],
         "📱 Appareils : " + str(u.get("limit", 2)),
         "⚡ Bandwidth : " + (str(q) + " Go" if q else "Illimité")]
    if q:
        L.append("📊 Utilisé   : " + X.fmt(used_bytes(u["name"])) + " / " + str(q) + " Go")
    L += ["📅 Créé      : " + fdate(u.get("created")),
          "⏳ Expire    : " + ex,
          "=" * 9 + " " + bf("CONNEXION") + " " + "=" * 9,
          "🌐 Hôte      : " + dom,
          "🔌 Port      : 443 (TLS)",
          "🛰 SNI       : " + dom,
          "🧭 WebSocket : " + path,
          "🔐 Clé publique SSH :",
          hostkey(),
          "📨 Payload   : " + pay]
    return L


def create(P, name, days, limit=None, hours=None, quota=None):
    if not NAME.fullmatch(name):
        return False, "Nom invalide (3 à 16 : minuscules, chiffres, - _)", None
    if any(u["name"].lower() == name for u in P.db_load()["users"]):
        return False, "Ce nom existe déjà", None
    try:
        pwd.getpwnam(name)
        return False, "Ce nom existe déjà sur le système", None
    except KeyError:
        pass
    ok, m, _ = ensure_infra(P)
    if not ok:
        return False, m, None
    cfg = P.load_cfg()
    u = {"name": name, "proto": "ssh", "pw": gen_pw(), "created": P.today().isoformat(), "blocked": False,
         "limit": limit or int(cfg.get("ssh_limit", 2)),
         "quota_gb": int(quota if quota is not None else cfg.get("ssh_quota", 0))}
    if hours:
        u["exp_ts"] = time.time() + hours * 3600
        u["expires"] = (datetime.datetime.now() + datetime.timedelta(hours=hours)).date().isoformat()
    elif days:
        u["expires"] = (P.today() + datetime.timedelta(days=days)).isoformat()
    else:
        u["expires"] = None
    ok, m = sys_create(u)
    if not ok:
        return False, m, None
    d = P.db_load()
    d["users"].append(u)
    P.db_save(d)
    reset_used(name)
    return True, "Compte créé", u


_old_extend = extend
_old_toggle = toggle
_old_delete = delete


def extend(P, name, days):
    ok, m = _old_extend(P, name, days)
    if ok:
        d = P.db_load()
        for x in d["users"]:
            if x["proto"] == "ssh" and x["name"] == name and x.get("quota_hit"):
                x.pop("quota_hit", None)
                x["blocked"] = False
                sh(["usermod", "-U", name])
                P.db_save(d)
        reset_used(name)
    return ok, m


def toggle(P, name):
    ok, m = _old_toggle(P, name)
    if ok:
        d = P.db_load()
        for x in d["users"]:
            if x["proto"] == "ssh" and x["name"] == name and x.get("quota_hit") and not x.get("blocked"):
                x.pop("quota_hit", None)
                P.db_save(d)
                reset_used(name)
    return ok, m


def delete(P, name):
    r = _old_delete(P, name)
    st = usage_all()
    if st.get("used", {}).pop(name, None) is not None:
        usave(st)
    return r


def acct(P):
    names = {u["name"] for u in P.db_load()["users"] if u["proto"] == "ssh"}
    st = usage_all()
    used = st.setdefault("used", {})
    seen = st.get("seen", {})
    now = {}
    rc, o = sh(["ps", "-eo", "pid=,args="])
    for ln in o.splitlines():
        m = re.match(r"\s*(\d+)\s+sshd: ([a-z][a-z0-9_-]*)@", ln)
        if not m or m.group(2) not in names:
            continue
        pid, name = m.group(1), m.group(2)
        try:
            io = open("/proc/" + pid + "/io").read()
            rch = int(re.search(r"rchar: (\d+)", io).group(1))
            stt = open("/proc/" + pid + "/stat").read().rsplit(")", 1)[1].split()[19]
        except Exception:
            continue
        k = pid + ":" + stt
        prev = seen.get(k, [0])[0]
        used[name] = used.get(name, 0) + max(0, rch - prev)
        now[k] = [rch, name]
    st["seen"] = now
    usave(st)


def enforce(P):
    purge_tests(P)
    try:
        acct(P)
    except Exception:
        pass
    d = P.db_load()
    used = usage_all().get("used", {})
    ch = False
    for u in d["users"]:
        if u["proto"] != "ssh" or u.get("blocked"):
            continue
        q = u.get("quota_gb") or 0
        if q and used.get(u["name"], 0) >= q * 1024 ** 3:
            u["blocked"] = True
            u["quota_hit"] = True
            ch = True
            sh(["usermod", "-L", u["name"]])
            sh(["pkill", "-KILL", "-u", u["name"]])
    if ch:
        P.db_save(d)
    users = {u["name"]: u for u in d["users"] if u["proto"] == "ssh"}
    for n, ss in sessions().items():
        u = users.get(n)
        if not u:
            continue
        if P.status(u) != "actif":
            for et, pid in ss:
                sh(["kill", str(pid)])
            continue
        ss.sort(reverse=True)
        for et, pid in ss[int(u.get("limit", 2)):]:
            sh(["kill", str(pid)])


def show_creds(P, w, u, title):
    if u["proto"] != "ssh":
        X.show_links(P, w, u, title)
        return
    out = P.box(title, [P.DM + "Ne partage ces infos qu'avec la personne concernée." + P.X], w, P.BL) + [""] + card(P, u)
    P.show(out)
    print()
    P.pause()


def s_create(w, P):
    name = P.ask("Nom (minuscules) : ").lower()
    dd = str(P.load_cfg().get("default_days", 30))
    r = P.ask(f"Durée en jours (0 = illimité) [{dd}] : ") or dd
    if not r.isdigit():
        return P.RD + "Durée invalide" + P.X
    dl = str(P.load_cfg().get("ssh_limit", 2))
    lm = P.ask(f"Appareils (connexions simultanées) [{dl}] : ") or dl
    if not lm.isdigit() or not 1 <= int(lm) <= 20:
        return P.RD + "Nombre d'appareils invalide (1 à 20)" + P.X
    dq = str(P.load_cfg().get("ssh_quota", 0))
    q = P.ask(f"Quota en Go (0 = illimité) [{dq}] : ") or dq
    if not q.isdigit() or int(q) > 100000:
        return P.RD + "Quota invalide" + P.X
    print(P.DM + "Création (quelques secondes la première fois)..." + P.X)
    ok, m, u = create(P, name, int(r), limit=int(lm), quota=int(q))
    if not ok:
        return P.res(False, m)
    show_creds(P, w, u, "✅ Compte SSH créé")
    return P.res(True, m)

