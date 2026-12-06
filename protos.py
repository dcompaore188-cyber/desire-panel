import base64, datetime, glob, json, os, re, secrets, shutil, subprocess, sys, time, urllib.parse, uuid
import tools as T

USAGE = "/opt/desire-panel/usage.json"
PORT = {"vmess": 10002, "trojan": 10003, "ss": 10004}
TAG = {"vmess": "desire-vmess-ws-443", "trojan": "desire-trojan-ws-443", "ss": "desire-ss-ws-443"}
ALL = {"vless": ["desire-vless-ws-443", "desire-vless-grpc-443"], "vmess": [TAG["vmess"]], "trojan": [TAG["trojan"]], "ss": [TAG["ss"]]}
SSM = "chacha20-ietf-poly1305"
LAB = {"vmess": ("🟣", "XRAY • VMESS"), "trojan": ("🟠", "XRAY • TROJAN"), "ss": ("🟢", "XRAY • SHADOWSOCKS")}


def apply(P, mut):
    try:
        cfg = json.load(open(P.XC))
    except Exception:
        return False, "Lecture de la config Xray impossible"
    mut(cfg)
    os.makedirs(P.BK, exist_ok=True)
    os.chmod(P.BK, 0o700)
    bak = P.BK + "/config.json.panel-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(int(time.time() * 1000) % 1000)
    shutil.copy2(P.XC, bak)
    new = P.XC.replace(".json", ".panel-new.json")
    st = os.stat(P.XC)
    with open(new, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chown(new, st.st_uid, st.st_gid)
    os.chmod(new, st.st_mode & 0o7777)
    t = T.sh(["xray", "run", "-test", "-config", new])
    if "Configuration OK" not in t:
        os.remove(new)
        return False, "Test Xray échoué : " + T.UU.sub("<uuid>", (t.splitlines() or ["?"])[-1])[:70]
    os.replace(new, P.XC)
    T.sh(["systemctl", "restart", "xray"])
    time.sleep(2)
    if not T.active("xray"):
        T.put(bak, P.XC)
        T.sh(["systemctl", "restart", "xray"])
        return False, "Xray ne démarre pas : config restaurée"
    for p in sorted(glob.glob(P.BK + "/config.json.panel-*"))[:-30]:
        try:
            os.remove(p)
        except Exception:
            pass
    return True, "Xray mis à jour"


def has_inbound(cfg, proto):
    return any(ib.get("tag") in ALL[proto] for ib in cfg.get("inbounds", []))


def paths(P):
    c = P.load_cfg()
    p = c.get("paths", {})
    ch = False
    for k in PORT:
        if k not in p:
            p[k] = "/" + secrets.token_hex(6)
            ch = True
    if ch:
        c["paths"] = p
        T.save_cfg(P, c)
    return p


def inbound(proto, path):
    ib = {"tag": TAG[proto], "listen": "127.0.0.1", "port": PORT[proto],
          "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": path}}}
    sec = secrets.token_hex(16)
    if proto == "vmess":
        ib["protocol"] = "vmess"
        ib["settings"] = {"clients": [{"id": str(uuid.uuid4()), "email": "base@desire-base"}]}
    elif proto == "trojan":
        ib["protocol"] = "trojan"
        ib["settings"] = {"clients": [{"password": sec, "email": "base@desire-base"}]}
    else:
        ib["protocol"] = "shadowsocks"
        ib["settings"] = {"clients": [{"password": sec, "method": SSM, "email": "base@desire-base"}], "network": "tcp,udp"}
    return ib


def ensure_nginx(P, proto, path):
    mk = "# desire-" + proto + "-ws"
    t = open(T.NG).read()
    if mk in t:
        return True, ""
    a = "listen [::]:443 ssl http2;"
    if t.count(a) != 1:
        return False, "Structure Nginx inattendue : rien n'a changé"
    blk = ("\n    " + mk + "\n    location ^~ " + path + " {\n"
           "        proxy_pass http://127.0.0.1:" + str(PORT[proto]) + ";\n"
           "        proxy_http_version 1.1;\n"
           "        proxy_set_header Upgrade $http_upgrade;\n"
           "        proxy_set_header Connection \"upgrade\";\n"
           "        proxy_set_header Host $host;\n"
           "        proxy_read_timeout 1h;\n"
           "        proxy_send_timeout 1h;\n"
           "    }")
    os.makedirs(P.BK, exist_ok=True)
    bak = P.BK + "/nginx-default.panel-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copyfile(T.NG, bak)
    open(T.NG, "w").write(t.replace(a, a + blk))
    if subprocess.run(["nginx", "-t"], capture_output=True).returncode != 0:
        shutil.copyfile(bak, T.NG)
        return False, "Test Nginx échoué : restauré"
    T.sh(["systemctl", "reload", "nginx"])
    return True, ""


def ensure_proto(P, proto):
    if proto == "vless":
        return True, ""
    p = paths(P)
    try:
        cfg = json.load(open(P.XC))
    except Exception:
        return False, "Lecture de la config Xray impossible"
    if not has_inbound(cfg, proto):
        ok, m = apply(P, lambda c: c.setdefault("inbounds", []).append(inbound(proto, p[proto])))
        if not ok:
            return False, m
    return ensure_nginx(P, proto, p[proto])


def ensure_stats(P):
    cfg = json.load(open(P.XC))
    done = ("stats" in cfg and any(ib.get("tag") == "api" for ib in cfg.get("inbounds", []))
            and cfg.get("policy", {}).get("levels", {}).get("0", {}).get("statsUserUplink"))
    if done:
        return True, ""

    def mut(c):
        c.setdefault("stats", {})
        a = c.setdefault("api", {"tag": "api"})
        a.setdefault("tag", "api")
        sv = a.setdefault("services", [])
        if "StatsService" not in sv:
            sv.append("StatsService")
        lv = c.setdefault("policy", {}).setdefault("levels", {}).setdefault("0", {})
        lv["statsUserUplink"] = True
        lv["statsUserDownlink"] = True
        if not any(ib.get("tag") == "api" for ib in c.setdefault("inbounds", [])):
            c["inbounds"].append({"listen": "127.0.0.1", "port": 10085, "protocol": "dokodemo-door",
                                  "settings": {"address": "127.0.0.1"}, "tag": "api"})
        r = c.setdefault("routing", {}).setdefault("rules", [])
        if not any(x.get("outboundTag") == "api" for x in r):
            r.insert(0, {"type": "field", "inboundTag": ["api"], "outboundTag": "api"})
    return apply(P, mut)


def client(P, u):
    em = u["name"] + P.MARK
    if u["proto"] in ("vless", "vmess"):
        return {"id": u["uuid"], "email": em}
    if u["proto"] == "trojan":
        return {"password": u["pw"], "email": em}
    return {"password": u["pw"], "method": SSM, "email": em}


def sync(P, proto):
    d = P.db_load()
    cl = [client(P, u) for u in d["users"] if u["proto"] == proto and P.status(u) == "actif"]
    try:
        cfg = json.load(open(P.XC))
    except Exception:
        return False, "Lecture de la config Xray impossible"
    if not has_inbound(cfg, proto):
        return False, "Accès " + proto.upper() + " absent de Xray"

    def mut(c):
        for ib in c.get("inbounds", []):
            if ib.get("tag") in ALL[proto]:
                st = ib.setdefault("settings", {})
                keep = [x for x in st.get("clients", []) if not str(x.get("email", "")).endswith(P.MARK)]
                st["clients"] = keep + cl
    return apply(P, mut)


def autosync_all(P):
    out = []
    try:
        cfg = json.load(open(P.XC))
    except Exception:
        return out
    d = P.db_load()
    for proto in ALL:
        if not has_inbound(cfg, proto):
            continue
        want = sorted(json.dumps(client(P, u), sort_keys=True) for u in d["users"] if u["proto"] == proto and P.status(u) == "actif")
        have = None
        for ib in cfg["inbounds"]:
            if ib.get("tag") in ALL[proto]:
                have = sorted(json.dumps(x, sort_keys=True) for x in ib.get("settings", {}).get("clients", []) if str(x.get("email", "")).endswith(P.MARK))
                break
        if have != want:
            ok, m = sync(P, proto)
            print(proto, ":", m)
            out.append((ok, m))
            if ok:
                cfg = json.load(open(P.XC))
    return out


def change(P, proto, fn):
    ok, m = ensure_proto(P, proto)
    if not ok:
        return False, m
    d = P.db_load()
    old = json.loads(json.dumps(d))
    fn(d)
    P.db_save(d)
    ok, m = sync(P, proto)
    if not ok:
        P.db_save(old)
    return ok, m


def links(P, u):
    dom = P.load_cfg()["domain"]
    p = paths(P)
    q = urllib.parse.quote
    pr, nm = u["proto"], u["name"]
    if pr == "vmess":
        j = {"v": "2", "ps": nm + "-VMess", "add": dom, "port": "443", "id": u["uuid"], "aid": "0", "scy": "auto", "net": "ws",
             "type": "none", "host": dom, "path": p["vmess"], "tls": "tls", "sni": dom, "alpn": "http/1.1", "fp": "chrome"}
        return [("VMess WS", "vmess://" + base64.b64encode(json.dumps(j).encode()).decode())]
    if pr == "trojan":
        return [("Trojan WS", "trojan://" + q(u["pw"]) + "@" + dom + ":443?security=tls&sni=" + dom + "&type=ws&host=" + dom + "&path=" + q(p["trojan"], safe="") + "&alpn=http%2F1.1&fp=chrome#" + q(nm) + "-Trojan")]
    if pr == "ss":
        cred = base64.urlsafe_b64encode((SSM + ":" + u["pw"]).encode()).decode().rstrip("=")
        return [("Shadowsocks WS", "ss://" + cred + "@" + dom + ":443?type=ws&security=tls&host=" + dom + "&path=" + q(p["ss"], safe="") + "&sni=" + dom + "#" + q(nm) + "-SS")]
    return P.links(u)


# ---------- menus protocoles ----------
def plist(P, proto):
    return [u for u in P.db_load()["users"] if u["proto"] == proto]


def upd(proto, name, f):
    def g(d):
        for x in d["users"]:
            if x["proto"] == proto and x["name"] == name:
                f(x)
    return g


def pick(w, P, proto, title):
    us = plist(P, proto)
    if not us:
        return None
    ls = [f"{P.NU}[{i}]{P.X} {u['name'][:14]:<14} {P.st_color(P.status(u))}{P.status(u):<6}{P.X} {P.dl(u)}" for i, u in enumerate(us, 1)]
    ls.append(f"{P.NU}[0]{P.X} « Retour")
    P.show(P.box(title, ls, w, P.BL))
    c = P.ask("Numéro > ")
    return us[int(c) - 1] if c.isdigit() and 1 <= int(c) <= len(us) else None


def show_links(P, w, u, title):
    lines = [f"👤 {P.WH}{u['name']}{P.X} · {P.st_color(P.status(u))}{P.status(u)}{P.X} · {P.dl(u)}",
             f"{P.DM}Ne partage ces liens qu'avec la personne concernée.{P.X}"]
    out = P.box(title, lines, w, P.BL)
    for lab, lk in links(P, u):
        out += ["", P.OR + lab + " :" + P.X, lk]
    P.show(out)
    print()
    P.pause()


def create(w, P, proto):
    name = P.ask("Nom : ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,20}", name):
        return P.RD + "Nom invalide (3 à 20 : lettres, chiffres, - _)" + P.X
    if any(u["name"].lower() == name.lower() for u in P.db_load()["users"]):
        return P.RD + "Ce nom existe déjà" + P.X
    dd = str(P.load_cfg().get("default_days", 30))
    r = P.ask(f"Durée en jours (0 = illimité) [{dd}] : ") or dd
    if not r.isdigit():
        return P.RD + "Durée invalide" + P.X
    days = int(r)
    u = {"name": name, "proto": proto, "created": P.today().isoformat(),
         "expires": (P.today() + datetime.timedelta(days=days)).isoformat() if days else None, "blocked": False}
    if proto == "vmess":
        u["uuid"] = str(uuid.uuid4())
    else:
        u["pw"] = secrets.token_urlsafe(12)
    print(P.DM + "Application sur Xray (quelques secondes)..." + P.X)
    ok, m = change(P, proto, lambda d: d["users"].append(u))
    if not ok:
        return P.res(False, m)
    show_links(P, w, u, "✅ Utilisateur créé")
    return P.res(True, m)


def lst(w, P, proto):
    us = plist(P, proto)
    if not us:
        return P.DM + "Aucun utilisateur pour l'instant." + P.X
    ls = [f"{P.NU}[{i}]{P.X} {u['name'][:14]:<14} {P.st_color(P.status(u))}{P.status(u):<6}{P.X} {P.dl(u)}" for i, u in enumerate(us, 1)]
    P.show(P.box("📋 UTILISATEURS", ls, w, P.BL))
    print()
    P.pause()
    return ""


def extend(w, P, proto):
    u = pick(w, P, proto, "⏳ PROLONGER")
    if not u:
        return ""
    r = P.ask("Jours à ajouter : ")
    if not r.isdigit() or int(r) == 0:
        return P.RD + "Durée invalide" + P.X

    def f(x):
        e = x.get("expires")
        base = max(P.today(), datetime.date.fromisoformat(e)) if e else P.today()
        x["expires"] = (base + datetime.timedelta(days=int(r))).isoformat()
    ok, m = change(P, proto, upd(proto, u["name"], f))
    return P.res(ok, m)


def delete(w, P, proto):
    u = pick(w, P, proto, "❌ SUPPRIMER")
    if not u:
        return ""
    if P.ask(f"Supprimer {u['name']} ? (oui/non) : ").lower() not in ("oui", "o"):
        return P.DM + "Annulé" + P.X
    ok, m = change(P, proto, lambda d: d.__setitem__("users", [x for x in d["users"] if not (x["proto"] == proto and x["name"] == u["name"])]))
    return P.res(ok, m)


def block(w, P, proto):
    u = pick(w, P, proto, "⛔ BLOQUER / DÉBLOQUER")
    if not u:
        return ""
    ok, m = change(P, proto, upd(proto, u["name"], lambda x: x.__setitem__("blocked", not x.get("blocked", False))))
    return P.res(ok, m)


def links_menu(w, P, proto):
    u = pick(w, P, proto, "🔗 LIENS DE CONNEXION")
    if u:
        show_links(P, w, u, "🔗 Liens")
    return ""


def sync_menu(w, P, proto):
    ok, m = ensure_proto(P, proto)
    if ok:
        ok, m = sync(P, proto)
    return P.res(ok, m)


def proto_menu(w, P, proto):
    ic, nm = LAB[proto]
    acts = {"1": create, "2": lst, "3": extend, "4": delete, "5": block, "6": links_menu, "7": sync_menu}
    msg = ""
    while True:
        us = plist(P, proto)
        act = sum(1 for u in us if P.status(u) == "actif")
        lines = [f"👥 {P.GR}{len(us)}{P.X} utilisateur(s) · {P.GR}{act}{P.X} actif(s)", "",
                 f"{P.NU}[01]{P.X} ➕ Créer un utilisateur",
                 f"{P.NU}[02]{P.X} 📋 Lister les utilisateurs",
                 f"{P.NU}[03]{P.X} ⏳ Prolonger la durée",
                 f"{P.NU}[04]{P.X} ❌ Supprimer",
                 f"{P.NU}[05]{P.X} ⛔ Bloquer / débloquer",
                 f"{P.NU}[06]{P.X} 🔗 Afficher les liens",
                 f"{P.NU}[07]{P.X} 🔄 Synchroniser Xray",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box(ic + " " + nm, lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        c = P.ask("Choix > ").lstrip("0") or "0"
        if c == "0":
            return
        msg = acts[c](w, P, proto) if c in acts else P.RD + "Choix invalide" + P.X


# ---------- consommation ----------
def ujson():
    try:
        return json.load(open(USAGE))
    except Exception:
        return {}


def fmt(b):
    return f"{b / 1024 ** 3:.1f} Go" if b >= 1024 ** 3 else f"{b / 1024 ** 2:.0f} Mo"


def collect(P):
    out = T.sh(["xray", "api", "statsquery", "-s", "127.0.0.1:10085", "-pattern", "user>>>", "-reset"], 20)
    try:
        data = json.loads(out[out.find("{"):])
    except Exception:
        return False
    u = ujson()
    dd = u.setdefault("days", {}).setdefault(P.today().isoformat(), {})
    last = u.setdefault("last", {})
    now = time.time()
    for s in data.get("stat", []):
        parts = s.get("name", "").split(">>>")
        if len(parts) != 4 or parts[0] != "user":
            continue
        try:
            v = int(s.get("value", 0) or 0)
        except Exception:
            continue
        if v <= 0:
            continue
        cur = dd.setdefault(parts[1], [0, 0])
        cur[0 if parts[3] == "uplink" else 1] += v
        last[parts[1]] = now
    for k in sorted(u["days"])[:-62]:
        del u["days"][k]
    u["ok"] = True
    tmp = USAGE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(u, f)
    os.replace(tmp, USAGE)
    return True


def summary(P):
    u = ujson()
    if not u.get("ok"):
        return {"on": "—", "h": "—", "a": "—", "m": "—"}
    now = time.time()
    on = sum(1 for e, ts in u.get("last", {}).items() if e.endswith(P.MARK) and now - ts < 300)
    days = u.get("days", {})
    t = P.today()

    def tot(keys):
        return sum(sum(v) for k in keys for v in days.get(k, {}).values())
    y = (t - datetime.timedelta(days=1)).isoformat()
    ms = [k for k in days if k[:7] == t.isoformat()[:7]]
    return {"on": on, "h": fmt(tot([y])), "a": fmt(tot([t.isoformat()])), "m": fmt(tot(ms))}


def conso(w, P):
    msg = ""
    while True:
        s = summary(P)
        u = ujson()
        days = u.get("days", {})
        t = P.today().isoformat()
        per = {}
        for k, dv in days.items():
            if k[:7] != t[:7]:
                continue
            for em, v in dv.items():
                a = per.setdefault(em, [0, 0])
                a[0] += sum(v)
                if k == t:
                    a[1] += sum(v)
        lines = [f"📊 Hier {P.GR}{s['h']}{P.X} · auj. {P.GR}{s['a']}{P.X}", f"📅 Mois {P.GR}{s['m']}{P.X} · 👥 En ligne {P.GR}{s['on']}{P.X}", ""]
        if not u.get("ok"):
            lines.append(P.DM + "En attente de la première collecte (2 min)." + P.X)
        else:
            lines.append(P.OR + "Top 10 du mois (auj. / mois)" + P.X)
            for em, (mo, to) in sorted(per.items(), key=lambda x: -x[1][0])[:10]:
                lines.append(f"{em.replace(P.MARK, '')[:14]:<14} {fmt(to):>8} {fmt(mo):>8}")
        lines += ["", f"{P.NU}[01]{P.X} 🧹 Remise à zéro", f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("📊 CONSOMMATION", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        c = P.ask("Choix > ").lstrip("0") or "0"
        if c == "0":
            return
        if c == "1":
            if P.ask("Tout remettre à zéro ? (oui/non) : ").lower() in ("oui", "o"):
                try:
                    os.remove(USAGE)
                except Exception:
                    pass
                msg = P.res(True, "Statistiques remises à zéro")
        else:
            msg = P.RD + "Choix invalide" + P.X


def run(n, w, P):
    if n == 7:
        conso(w, P)
    else:
        proto_menu(w, P, {1: "vmess", 3: "trojan", 4: "ss"}[n])


# ---------- v3 : préfixe des liens ----------
def _prefixed(P, lst):
    pf = P.load_cfg().get("link_prefix", "").strip()
    if not pf:
        return lst
    out = []
    for lab, lk in lst:
        try:
            if lk.startswith("vmess://"):
                raw = lk[8:]
                j = json.loads(base64.b64decode(raw + "=" * (-len(raw) % 4)).decode())
                j["ps"] = pf + "-" + str(j.get("ps", ""))
                lk = "vmess://" + base64.b64encode(json.dumps(j).encode()).decode()
            elif "#" in lk:
                head, frag = lk.rsplit("#", 1)
                lk = head + "#" + urllib.parse.quote(pf) + "-" + frag
        except Exception:
            pass
        out.append((lab, lk))
    return out


_links_base = links


def links(P, u):
    return _prefixed(P, _links_base(P, u))
