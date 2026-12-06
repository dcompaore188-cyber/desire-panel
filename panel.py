#!/usr/bin/env python3
import datetime, glob, json, os, re, shutil, signal, subprocess, sys, time, unicodedata, urllib.parse, uuid

BASE = "/opt/desire-panel"
CFG = BASE + "/config.json"
DB = BASE + "/users.json"
XC = "/usr/local/etc/xray/config.json"
BK = "/root/backup-xray"
TAGS = {"vless": ["desire-vless-ws-443", "desire-vless-grpc-443"]}
MARK = "@desire"
DEFAULT = {"domain": "desiredigital.online", "title": "D É S I R É   D I G I T A L"}

BL = "\033[38;5;33m"
OR = "\033[38;5;215m"
GR = "\033[38;5;78m"
RD = "\033[38;5;203m"
WH = "\033[1;97m"
DM = "\033[38;5;245m"
PK = "\033[38;5;213m"
NU = "\033[38;5;72m"
X = "\033[0m"
ANSI = re.compile(r"\033\[[0-9;]*m")

PROTO = [(1, "🟣", "XRAY • VMESS"), (2, "🔵", "XRAY • VLESS"), (3, "🟠", "XRAY • TROJAN"), (4, "🟢", "XRAY • SHADOWSOCKS")]
TOOLS = [(6, "👥", "UTILISATEURS"), (7, "📊", "CONSOMMATION"), (8, "💻", "SYSTÈME"), (9, "🔧", "SERVICES"),
         (10, "💾", "SAUVEGARDES"), (11, "🔩", "PARAMÈTRES"), (12, "🤖", "BOT TELEGRAM"), (13, "🎁", "COMPTE TEST 24H")]
NAMES = {n: ic + " " + nm for n, ic, nm in PROTO + TOOLS}
NAMES[5] = "🔒 SSH"


def cw(ch):
    if unicodedata.combining(ch) or ch in "\ufe0f\u200d":
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def vlen(s):
    return sum(cw(c) for c in ANSI.sub("", s))


def clip(s, n):
    out, w, i = "", 0, 0
    while i < len(s):
        m = ANSI.match(s, i)
        if m:
            out += m.group()
            i = m.end()
            continue
        c = cw(s[i])
        if w + c > n:
            break
        out += s[i]
        w += c
        i += 1
    return out + X


def box(title, lines, w, tcolor, tag=None):
    inner = w - 4
    t = " " + title + " "
    left = max(0, (w - 2 - vlen(t)) // 2)
    right = max(0, w - 2 - vlen(t) - left)
    out = [BL + "╔" + "═" * left + X + tcolor + t + X + BL + "═" * right + "╗" + X]
    for ln in lines:
        ln = clip(ln, inner)
        out.append(BL + "║" + X + " " + ln + " " * (inner - vlen(ln)) + " " + BL + "║" + X)
    if tag:
        t2 = " " + tag + " "
        l2 = max(0, (w - 2 - vlen(t2)) // 2)
        r2 = max(0, w - 2 - vlen(t2) - l2)
        out.append(BL + "╚" + "═" * l2 + X + OR + t2 + X + BL + "═" * r2 + "╝" + X)
    else:
        out.append(BL + "╚" + "═" * (w - 2) + "╝" + X)
    return out


def load_cfg():
    c = dict(DEFAULT)
    try:
        c.update(json.load(open(CFG, encoding="utf-8")))
    except Exception:
        pass
    return c


def osname():
    try:
        for ln in open("/etc/os-release"):
            if ln.startswith("PRETTY_NAME="):
                return ln.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return "Linux"


def meminfo():
    d = {}
    try:
        for ln in open("/proc/meminfo"):
            k, v = ln.split(":", 1)
            d[k] = int(v.split()[0])
    except Exception:
        pass
    tot = d.get("MemTotal", 0) // 1024
    return tot - d.get("MemAvailable", 0) // 1024, tot


def uptime():
    try:
        s = int(float(open("/proc/uptime").read().split()[0]))
    except Exception:
        return "?"
    j, r = divmod(s, 86400)
    h, r = divmod(r, 3600)
    return f"{j}j {h}h" if j else f"{h}h {r // 60}min"


# ---------- base des utilisateurs ----------
def today():
    return datetime.date.today()


def db_load():
    try:
        d = json.load(open(DB, encoding="utf-8"))
        d.setdefault("users", [])
        return d
    except Exception:
        return {"users": []}


def db_save(d):
    tmp = DB + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DB)


def status(u):
    if u.get("blocked"):
        return "bloqué"
    ts = u.get("exp_ts")
    if ts and time.time() > ts:
        return "expiré"
    e = u.get("expires")
    if e and datetime.date.fromisoformat(e) < today():
        return "expiré"
    return "actif"


def st_color(s):
    return {"actif": GR, "bloqué": RD, "expiré": OR}.get(s, X)


def dl(u):
    e = u.get("expires")
    if not e:
        return "illimité"
    n = (datetime.date.fromisoformat(e) - today()).days
    return f"{n}j" if n >= 0 else "fini"


# ---------- Xray ----------
def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def xray_sync(proto):
    try:
        cfg = json.load(open(XC))
    except Exception:
        return False, "Lecture de la config Xray impossible"
    d = db_load()
    act = [u for u in d["users"] if u["proto"] == proto and status(u) == "actif"]
    found = 0
    for ib in cfg.get("inbounds", []):
        if ib.get("tag") in TAGS[proto]:
            found += 1
            st = ib.setdefault("settings", {})
            cl = [c for c in st.setdefault("clients", []) if not str(c.get("email", "")).endswith(MARK)]
            cl += [{"id": u["uuid"], "email": u["name"] + MARK} for u in act]
            st["clients"] = cl
    if not found:
        return False, "Aucun accès " + proto.upper() + " trouvé dans Xray"
    os.makedirs(BK, exist_ok=True)
    bak = BK + "/config.json.panel-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(XC, bak)
    new = XC.replace(".json", ".panel-new.json")
    stt = os.stat(XC)
    with open(new, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chown(new, stt.st_uid, stt.st_gid)
    os.chmod(new, stt.st_mode & 0o7777)
    t = run(["xray", "run", "-test", "-config", new])
    if "Configuration OK" not in (t.stdout + t.stderr):
        os.remove(new)
        return False, "Test Xray échoué : rien n'a changé"
    os.replace(new, XC)
    run(["systemctl", "restart", "xray"])
    time.sleep(2)
    if run(["systemctl", "is-active", "xray"]).stdout.strip() != "active":
        shutil.copy2(bak, XC)
        run(["systemctl", "restart", "xray"])
        return False, "Xray ne démarre pas : config restaurée"
    for p in sorted(glob.glob(BK + "/config.json.panel-*"))[:-30]:
        try:
            os.remove(p)
        except Exception:
            pass
    return True, "Xray mis à jour (sauvegarde : " + os.path.basename(bak) + ")"


def change(fn, proto="vless"):
    d = db_load()
    old = json.loads(json.dumps(d))
    fn(d)
    db_save(d)
    ok, msg = xray_sync(proto)
    if not ok:
        db_save(old)
    return ok, msg


def links(u):
    dom = load_cfg()["domain"]
    try:
        cfg = json.load(open(XC))
    except Exception:
        cfg = {}
    ws_path, svc = "/vless", None
    for ib in cfg.get("inbounds", []):
        ss = ib.get("streamSettings", {})
        if ib.get("tag") == TAGS["vless"][0]:
            ws_path = ss.get("wsSettings", {}).get("path", ws_path)
        if ib.get("tag") == TAGS["vless"][1]:
            svc = ss.get("grpcSettings", {}).get("serviceName")
    q = urllib.parse.quote
    out = []
    if svc:
        out.append(("gRPC", f"vless://{u['uuid']}@{dom}:443?encryption=none&security=tls&sni={dom}&type=grpc&serviceName={svc}&mode=gun&alpn=h2#{q(u['name'])}-gRPC"))
    out.append(("WebSocket", f"vless://{u['uuid']}@{dom}:443?encryption=none&security=tls&sni={dom}&fp=chrome&type=ws&host={dom}&path={q(ws_path, safe='')}#{q(u['name'])}-WS"))
    return out


# ---------- interface ----------
def ask(p):
    return input(PK + p + X).strip()


def pause():
    input(DM + "Entrée pour continuer..." + X)


def show(lines):
    sys.stdout.write("\033[2J\033[H" + "\n".join(lines) + "\n")
    sys.stdout.flush()


def vless_users():
    return [u for u in db_load()["users"] if u["proto"] == "vless"]


def pick(us, w, title):
    if not us:
        return None
    lines = [f"{NU}[{i}]{X} {u['name'][:14]:<14} {st_color(status(u))}{status(u):<6}{X} {dl(u)}" for i, u in enumerate(us, 1)]
    lines.append(f"{NU}[0]{X} « Retour")
    show(box(title, lines, w, BL))
    c = ask("Numéro > ")
    if c.isdigit() and 1 <= int(c) <= len(us):
        return us[int(c) - 1]
    return None


def show_links(u, w, title):
    lines = [f"👤 {WH}{u['name']}{X} · {st_color(status(u))}{status(u)}{X} · {dl(u)}",
             f"{DM}Ne partage ces liens qu'avec la personne concernée.{X}"]
    out = box(title, lines, w, BL)
    for lab, lk in links(u):
        out += ["", OR + lab + " :" + X, lk]
    show(out)
    print()
    pause()


def res(ok, m):
    return (GR if ok else RD) + m + X


def vl_create(w):
    name = ask("Nom : ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,20}", name):
        return RD + "Nom invalide (3 à 20 : lettres, chiffres, - _)" + X
    if any(u["name"].lower() == name.lower() for u in vless_users()):
        return RD + "Ce nom existe déjà" + X
    dd = str(load_cfg().get("default_days", 30))
    r = ask(f"Durée en jours (0 = illimité) [{dd}] : ") or dd
    if not r.isdigit():
        return RD + "Durée invalide" + X
    days = int(r)
    u = {"name": name, "uuid": str(uuid.uuid4()), "proto": "vless", "created": today().isoformat(),
         "expires": (today() + datetime.timedelta(days=days)).isoformat() if days else None, "blocked": False}
    ok, m = change(lambda d: d["users"].append(u))
    if not ok:
        return res(False, m)
    show_links(u, w, "✅ Utilisateur créé")
    return res(True, m)


def vl_list(w):
    us = vless_users()
    if not us:
        return DM + "Aucun utilisateur pour l'instant." + X
    lines = [f"{NU}[{i}]{X} {u['name'][:14]:<14} {st_color(status(u))}{status(u):<6}{X} {dl(u)}" for i, u in enumerate(us, 1)]
    show(box("📋 UTILISATEURS VLESS", lines, w, BL))
    print()
    pause()
    return ""


def vl_extend(w):
    u = pick(vless_users(), w, "⏳ PROLONGER")
    if not u:
        return ""
    r = ask("Jours à ajouter : ")
    if not r.isdigit() or int(r) == 0:
        return RD + "Durée invalide" + X

    def f(d):
        for x in d["users"]:
            if x["proto"] == "vless" and x["name"] == u["name"]:
                e = x.get("expires")
                base = max(today(), datetime.date.fromisoformat(e)) if e else today()
                x["expires"] = (base + datetime.timedelta(days=int(r))).isoformat()
    ok, m = change(f)
    return res(ok, m)


def vl_delete(w):
    u = pick(vless_users(), w, "❌ SUPPRIMER")
    if not u:
        return ""
    if ask(f"Supprimer {u['name']} ? (oui/non) : ").lower() not in ("oui", "o"):
        return DM + "Annulé" + X
    ok, m = change(lambda d: d.__setitem__("users", [x for x in d["users"] if not (x["proto"] == "vless" and x["name"] == u["name"])]))
    return res(ok, m)


def vl_block(w):
    u = pick(vless_users(), w, "⛔ BLOQUER / DÉBLOQUER")
    if not u:
        return ""

    def f(d):
        for x in d["users"]:
            if x["proto"] == "vless" and x["name"] == u["name"]:
                x["blocked"] = not x.get("blocked", False)
    ok, m = change(f)
    return res(ok, m)


def vl_links(w):
    u = pick(vless_users(), w, "🔗 LIENS DE CONNEXION")
    if u:
        show_links(u, w, "🔗 Liens")
    return ""


def vl_sync(w):
    ok, m = xray_sync("vless")
    return res(ok, m)


def vless_menu(w):
    msg = ""
    acts = {"1": vl_create, "2": vl_list, "3": vl_extend, "4": vl_delete, "5": vl_block, "6": vl_links, "7": vl_sync}
    while True:
        us = vless_users()
        act = sum(1 for u in us if status(u) == "actif")
        lines = [f"👥 {GR}{len(us)}{X} utilisateur(s) · {GR}{act}{X} actif(s)", "",
                 f"{NU}[01]{X} ➕ Créer un utilisateur",
                 f"{NU}[02]{X} 📋 Lister les utilisateurs",
                 f"{NU}[03]{X} ⏳ Prolonger la durée",
                 f"{NU}[04]{X} ❌ Supprimer",
                 f"{NU}[05]{X} ⛔ Bloquer / débloquer",
                 f"{NU}[06]{X} 🔗 Afficher les liens",
                 f"{NU}[07]{X} 🔄 Synchroniser Xray",
                 f"{NU}[00]{X} « Retour"]
        show(box("🔵 XRAY • VLESS", lines, w, BL))
        if msg:
            print(msg)
            msg = ""
        c = ask("Choix > ").lstrip("0") or "0"
        if c == "0":
            return
        if c in acts:
            msg = acts[c](w)
        else:
            msg = RD + "Choix invalide" + X


def screen():
    w = ui_width()
    c = load_cfg()
    used, tot = meminfo()
    du = shutil.disk_usage("/")
    g = 1024 ** 3
    try:
        load = os.getloadavg()[0]
    except Exception:
        load = 0.0
    allu = db_load()["users"]
    nb = sum(1 for u in allu if u.get("blocked"))
    try:
        import protos
        sv = protos.summary(sys.modules[__name__])
    except Exception:
        sv = {"on": "—", "h": "—", "a": "—", "m": "—"}
    head = [
        f"💻 Système : {GR}{osname()}{X}",
        f"💾 RAM     : {GR}{used}/{tot} Mo{X}",
        f"🧠 CPU     : {GR}{os.cpu_count()} cœur(s) · charge {load:.2f}{X}",
        f"⏳ Uptime  : {GR}{uptime()}{X}",
        f"💽 Disque  : {GR}{du.used / g:.1f}/{du.total / g:.1f} Go{X}",
        f"🔗 Domaine : {GR}{c['domain']}{X}",
        f"👥 En ligne {GR}{sv['on']}{X}  📦 Total {WH}{len(allu)}{X}  ⛔ Bloqué {RD}{nb}{X}",
        f"📊 Hier {GR}{sv['h']}{X} · auj. {GR}{sv['a']}{X} · mois {GR}{sv['m']}{X}",
    ]
    proto = [f"{NU}[{n:02d}]{X} {ic} {nm}" for n, ic, nm in PROTO]
    proto.append(f"{NU}[05]{X} 🔒 SSH")
    tools = [f"{NU}[{n:02d}]{X} {ic} {nm}" for n, ic, nm in TOOLS]
    tools.append(f"{NU}[00]{X} 🚪 Quitter")
    out = box(c["title"], head, w, OR, "Panel V1 · Xray")
    out += box("PROTOCOLES & SERVICES", proto, w, BL)
    out += box("OUTILS & ADMINISTRATION", tools, w, BL)
    return "\n".join(out), w


def main():
    if "--sync" in sys.argv:
        import protos
        protos.autosync_all(sys.modules[__name__])
        try:
            import sshmod
            sshmod.reconcile(sys.modules[__name__])
        except Exception:
            pass
        return
    if "--collect" in sys.argv:
        import protos
        protos.collect(sys.modules[__name__])
        try:
            import sshmod
            sshmod.enforce(sys.modules[__name__])
        except Exception:
            pass
        protos.autosync_all(sys.modules[__name__])
        return
    if "--once" in sys.argv:
        print(screen()[0])
        return
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *a: sys.exit(0))
    sys.stdout.write("\033[?1049h")
    ui_calib()
    msg = ""
    try:
        while True:
            txt, w = screen()
            sys.stdout.write("\033[2J\033[H" + txt + "\n")
            if msg:
                sys.stdout.write(RD + msg + X + "\n")
                msg = ""
            sys.stdout.flush()
            c = ask("💎 DÉSIRÉ DIGITAL > ")
            if not c.isdigit():
                msg = "Choix invalide"
                continue
            n = int(c)
            if n == 0:
                break
            if n not in NAMES:
                msg = "Choix invalide"
                continue
            if n == 2:
                vless_menu(w)
                continue
            if n in (6, 8, 9, 10, 11):
                import tools
                tools.run(n, w, sys.modules[__name__])
                continue
            if n in (1, 3, 4, 7):
                import protos
                protos.run(n, w, sys.modules[__name__])
                continue
            if n == 12:
                import botmenu
                botmenu.run(w, sys.modules[__name__])
                continue
            if n in (5, 13):
                import sshmod
                sshmod.run(n, w, sys.modules[__name__])
                continue
            body = ["Le SSH viendra après la première version."] if n == 5 else ["Cette section sera construite à l'étape suivante."]
            body.append(DM + "Appuie sur Entrée pour revenir." + X)
            show(box(NAMES[n], body, w, BL))
            input("")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        sys.stdout.write("\033[?1049l")
        sys.stdout.flush()


ui_width = lambda: max(36, min(shutil.get_terminal_size((46, 24)).columns, 50))
ui_calib = lambda: None
try:
    import ui
    ui.install(sys.modules[__name__])
    import dash
    dash.install(sys.modules[__name__])
except Exception:
    pass


if __name__ == "__main__":
    main()
