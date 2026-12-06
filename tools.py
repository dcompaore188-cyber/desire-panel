import glob, json, os, re, shutil, subprocess, time

UU = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
NG = "/etc/nginx/sites-available/default"
SV = [("Xray", ["xray"]), ("Nginx", ["nginx"]), ("Panel web", ["panel-web"]), ("SSH", ["ssh", "ssh.socket"]), ("Synchro auto", ["desire-panel-sync.timer"])]


def sh(cmd, t=25):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=t)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return str(e)


def active(name):
    return sh(["systemctl", "is-active", name]) == "active"


def put(src, dst):
    st = os.stat(dst) if os.path.exists(dst) else None
    shutil.copyfile(src, dst)
    if st:
        os.chown(dst, st.st_uid, st.st_gid)
        os.chmod(dst, st.st_mode & 0o7777)
    else:
        os.chmod(dst, 0o600)


def run(n, w, P):
    {6: users, 8: system, 9: services, 10: backups, 11: settings}[n](w, P)


def autosync(P):
    out = []
    try:
        cfg = json.load(open(P.XC))
    except Exception:
        print("Config Xray illisible")
        return [(False, "Config Xray illisible")]
    d = P.db_load()
    for pr, tags in P.TAGS.items():
        want = sorted((u["uuid"], u["name"] + P.MARK) for u in d["users"] if u["proto"] == pr and P.status(u) == "actif")
        have = None
        for ib in cfg.get("inbounds", []):
            if ib.get("tag") in tags:
                have = sorted((c["id"], c["email"]) for c in ib.get("settings", {}).get("clients", []) if str(c.get("email", "")).endswith(P.MARK))
                break
        if have is not None and have != want:
            ok, m = P.xray_sync(pr)
            print(pr, ":", m)
            out.append((ok, m))
    return out


# ---------- [06] Utilisateurs ----------
def clean(P):
    d = P.db_load()
    old = json.loads(json.dumps(d))
    exp = [u for u in d["users"] if P.status(u) == "expiré"]
    if not exp:
        return P.DM + "Aucun compte expiré" + P.X
    if P.ask(f"Supprimer {len(exp)} compte(s) expiré(s) ? (oui/non) : ").lower() not in ("oui", "o"):
        return P.DM + "Annulé" + P.X
    d["users"] = [u for u in d["users"] if P.status(u) != "expiré"]
    P.db_save(d)
    import protos
    for ok, m in protos.autosync_all(P):
        if not ok:
            P.db_save(old)
            return P.res(False, m)
    return P.res(True, f"{len(exp)} compte(s) supprimé(s)")


def users(w, P):
    msg = ""
    while True:
        us = P.db_load()["users"]
        cnt = {s: sum(1 for u in us if P.status(u) == s) for s in ("actif", "bloqué", "expiré")}
        lines = [f"👥 {P.GR}{len(us)}{P.X} compte(s) · {P.GR}{cnt['actif']}{P.X} actif(s)",
                 f"⛔ {P.RD}{cnt['bloqué']}{P.X} bloqué(s) · ⌛ {P.OR}{cnt['expiré']}{P.X} expiré(s)", "",
                 f"{P.NU}[01]{P.X} 📋 Tous les comptes",
                 f"{P.NU}[02]{P.X} ⛔ Bloqués",
                 f"{P.NU}[03]{P.X} ⌛ Expirés",
                 f"{P.NU}[04]{P.X} 🧹 Nettoyer les expirés",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("👥 UTILISATEURS", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch in ("1", "2", "3"):
            flt = {"1": None, "2": "bloqué", "3": "expiré"}[ch]
            sel = [u for u in us if flt is None or P.status(u) == flt]
            if not sel:
                msg = P.DM + "Aucun compte" + P.X
                continue
            ls = [f"{u['proto'][:5].upper():<5} {u['name'][:13]:<13} {P.st_color(P.status(u))}{P.status(u):<6}{P.X} {P.dl(u)}" for u in sel[:20]]
            if len(sel) > 20:
                ls.append(P.DM + f"... et {len(sel) - 20} autre(s)" + P.X)
            P.show(P.box("📋 COMPTES", ls, w, P.BL))
            print()
            P.pause()
        elif ch == "4":
            msg = clean(P)
        else:
            msg = P.RD + "Choix invalide" + P.X


# ---------- [08] Système ----------
def system(w, P):
    used, tot = P.meminfo()
    mi = {}
    for ln in open("/proc/meminfo"):
        k, v = ln.split(":", 1)
        mi[k] = int(v.split()[0])
    swt = mi.get("SwapTotal", 0) // 1024
    swu = swt - mi.get("SwapFree", 0) // 1024
    du = shutil.disk_usage("/")
    g = 1024 ** 3
    la = os.getloadavg()
    rx = tx = 0
    for ln in open("/proc/net/dev").read().splitlines()[2:]:
        name, v = ln.split(":", 1)
        if name.strip() == "lo":
            continue
        f = v.split()
        rx += int(f[0])
        tx += int(f[8])
    lines = [f"🧠 Charge : {P.GR}{la[0]:.2f} · {la[1]:.2f} · {la[2]:.2f}{P.X} ({os.cpu_count()} cœur)",
             f"💾 RAM    : {P.GR}{used}/{tot} Mo{P.X}",
             f"🔁 Swap   : {P.GR}{swu}/{swt} Mo{P.X}",
             f"💽 Disque : {P.GR}{du.used / g:.1f}/{du.total / g:.1f} Go{P.X}",
             f"🌐 Réseau : {P.GR}↓ {rx / g:.2f} Go · ↑ {tx / g:.2f} Go{P.X}",
             f"⏳ Uptime : {P.GR}{P.uptime()}{P.X}", "",
             P.OR + "Top 5 processus (CPU)" + P.X]
    for ln in sh(["ps", "-eo", "pcpu=,rss=,comm=", "--sort=-pcpu"]).splitlines()[:5]:
        f = ln.split(None, 2)
        if len(f) == 3:
            lines.append(f"{f[2][:16]:<16} {f[0]:>5}% {int(f[1]) // 1024:>4} Mo")
    P.show(P.box("💻 SYSTÈME", lines, w, P.BL))
    print()
    P.pause()


# ---------- [09] Services ----------
def logs(P, cmd, title):
    P.show([P.OR + title + " (UUID et IP masqués)" + P.X, ""])
    for ln in sh(cmd).splitlines()[-22:]:
        ln = re.sub(r"^\w{3} +\d+ [\d:]+ \S+ \S+: ", "", ln)
        ln = UU.sub("<uuid>", ln)
        ln = re.sub(r"client: [^,]+", "client: IP", ln)
        ln = re.sub(r"from [^ ]+ ", "from IP ", ln)
        ln = re.sub(r"/g[0-9a-f]{12}/", "/SERVICE/", ln)
        print(ln[:110])
    print()
    P.pause()


def restart_xray(P):
    if "Configuration OK" not in sh(["xray", "run", "-test", "-config", P.XC]):
        return P.res(False, "Test Xray échoué : pas de redémarrage")
    sh(["systemctl", "restart", "xray"])
    time.sleep(2)
    ok = active("xray")
    return P.res(ok, "Xray redémarré" if ok else "Xray ne repart pas !")


def reload_nginx(P):
    if subprocess.run(["nginx", "-t"], capture_output=True).returncode != 0:
        return P.res(False, "Test Nginx échoué : pas de rechargement")
    sh(["systemctl", "reload", "nginx"])
    return P.res(active("nginx"), "Nginx rechargé")


def services(w, P):
    msg = ""
    while True:
        lines = []
        for lab, units in SV:
            ok = any(active(u) for u in units)
            lines.append((P.GR + "● actif  " if ok else P.RD + "● arrêté") + P.X + " " + lab)
        lines += ["",
                  f"{P.NU}[01]{P.X} 🔄 Redémarrer Xray (test avant)",
                  f"{P.NU}[02]{P.X} 🔃 Recharger Nginx (test avant)",
                  f"{P.NU}[03]{P.X} 🔄 Redémarrer le panel web",
                  f"{P.NU}[04]{P.X} 📜 Logs Xray",
                  f"{P.NU}[05]{P.X} 📜 Erreurs Nginx",
                  f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🔧 SERVICES", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch == "1":
            msg = restart_xray(P)
        elif ch == "2":
            msg = reload_nginx(P)
        elif ch == "3":
            sh(["systemctl", "restart", "panel-web"])
            msg = P.res(active("panel-web"), "Panel web redémarré")
        elif ch == "4":
            logs(P, ["journalctl", "-u", "xray", "-n", "40", "--no-pager"], "Logs Xray")
        elif ch == "5":
            logs(P, ["tail", "-n", "40", "/var/log/nginx/error.log"], "Erreurs Nginx")
        else:
            msg = P.RD + "Choix invalide" + P.X


# ---------- [10] Sauvegardes ----------
def mk_backup(P, label=""):
    d = f"{P.BK}/panel-{time.strftime('%Y%m%d-%H%M%S')}{label}"
    os.makedirs(d, exist_ok=True)
    os.chmod(d, 0o700)
    for src, nm in ((P.XC, "config.json"), (NG, "nginx-default"), (P.DB, "users.json"), (P.CFG, "panel-config.json")):
        if os.path.exists(src):
            shutil.copyfile(src, d + "/" + nm)
    for o in sorted(glob.glob(P.BK + "/panel-*/"))[:-15]:
        shutil.rmtree(o, ignore_errors=True)
    return d


def label(p):
    n = os.path.basename(p.rstrip("/"))[6:]
    try:
        t = time.strptime(n[:15], "%Y%m%d-%H%M%S")
        return time.strftime("%d/%m %H:%M", t) + (" (avant restauration)" if "avant" in n else "")
    except Exception:
        return n


def restore(w, P):
    sets = sorted(glob.glob(P.BK + "/panel-*/"))[-9:]
    if not sets:
        return P.DM + "Aucune sauvegarde du panel" + P.X
    lines = [f"{P.NU}[{i}]{P.X} {label(s)}" for i, s in enumerate(sets, 1)] + [f"{P.NU}[0]{P.X} « Retour"]
    P.show(P.box("📥 RESTAURER", lines, w, P.BL))
    c = P.ask("Numéro > ")
    if not (c.isdigit() and 1 <= int(c) <= len(sets)):
        return ""
    src = sets[int(c) - 1].rstrip("/")
    if P.ask("Restaurer ? Xray sera redémarré (oui/non) : ").lower() not in ("oui", "o"):
        return P.DM + "Annulé" + P.X
    safe = mk_backup(P, "-avant-restauration")

    def revert(msg):
        put(safe + "/config.json", P.XC)
        if os.path.exists(safe + "/nginx-default"):
            put(safe + "/nginx-default", NG)
        sh(["systemctl", "restart", "xray"])
        return P.res(False, msg)

    if os.path.exists(src + "/config.json"):
        tmp = P.XC.replace(".json", ".restore-test.json")
        shutil.copyfile(src + "/config.json", tmp)
        t = sh(["xray", "run", "-test", "-config", tmp])
        os.remove(tmp)
        if "Configuration OK" not in t:
            return P.res(False, "Config Xray de la sauvegarde invalide : rien n'a changé")
        put(src + "/config.json", P.XC)
    if os.path.exists(src + "/nginx-default"):
        put(src + "/nginx-default", NG)
        if subprocess.run(["nginx", "-t"], capture_output=True).returncode != 0:
            return revert("Nginx invalide : tout remis comme avant")
    for nm, dst in (("users.json", P.DB), ("panel-config.json", P.CFG)):
        if os.path.exists(src + "/" + nm):
            put(src + "/" + nm, dst)
    sh(["systemctl", "restart", "xray"])
    time.sleep(2)
    if not active("xray"):
        return revert("Xray ne repart pas : tout remis comme avant")
    sh(["systemctl", "reload", "nginx"])
    return P.res(True, "Sauvegarde restaurée")


def backups(w, P):
    msg = ""
    while True:
        lines = [f"{P.NU}[01]{P.X} 💾 Créer une sauvegarde",
                 f"{P.NU}[02]{P.X} 📋 Lister les sauvegardes",
                 f"{P.NU}[03]{P.X} 📥 Restaurer",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("💾 SAUVEGARDES", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch == "1":
            mk_backup(P)
            msg = P.res(True, "Sauvegarde créée (Xray, Nginx, comptes, réglages)")
        elif ch == "2":
            ss = sorted(glob.glob(P.BK + "/panel-*/"))[-10:]
            ls = [f"{P.NU}[{i}]{P.X} {label(s)}" for i, s in enumerate(ss, 1)] or [P.DM + "Aucune sauvegarde" + P.X]
            P.show(P.box("📋 SAUVEGARDES", ls, w, P.BL))
            print()
            P.pause()
        elif ch == "3":
            msg = restore(w, P)
        else:
            msg = P.RD + "Choix invalide" + P.X


# ---------- [11] Paramètres ----------
def save_cfg(P, c):
    fd = os.open(P.CFG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=2, ensure_ascii=False)


def settings(w, P):
    msg = ""
    while True:
        c = P.load_cfg()
        tm = (P.GR + "active" if active("desire-panel-sync.timer") else P.RD + "inactive") + P.X
        lines = [f"🔗 Domaine : {P.GR}{c['domain']}{P.X}",
                 f"🔖 Titre   : {P.GR}{c['title']}{P.X}",
                 f"⏰ Durée par défaut : {P.GR}{c.get('default_days', 30)} j{P.X}",
                 f"🔄 Synchro auto : {tm} (chaque heure)", "",
                 f"{P.NU}[01]{P.X} 🔗 Changer le domaine",
                 f"{P.NU}[02]{P.X} 🔖 Changer le titre",
                 f"{P.NU}[03]{P.X} ⏰ Durée par défaut",
                 f"{P.NU}[04]{P.X} 📌 À propos",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🔩 PARAMÈTRES", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch == "1":
            v = P.ask("Nouveau domaine : ").lower()
            if "." in v and re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", v):
                c["domain"] = v
                save_cfg(P, c)
                msg = P.res(True, "Domaine mis à jour (dans les liens générés seulement)")
            else:
                msg = P.RD + "Domaine invalide" + P.X
        elif ch == "2":
            v = P.ask("Nouveau titre (ex. DÉSIRÉ DIGITAL) : ")
            words = v.upper().split()
            if words and len(v) <= 16:
                c["title"] = "   ".join(" ".join(x) for x in words)
                save_cfg(P, c)
                msg = P.res(True, "Titre mis à jour")
            else:
                msg = P.RD + "Titre invalide (16 caractères maximum)" + P.X
        elif ch == "3":
            v = P.ask("Durée par défaut en jours (0 = illimité) : ")
            if v.isdigit() and int(v) <= 3650:
                c["default_days"] = int(v)
                save_cfg(P, c)
                msg = P.res(True, "Durée par défaut mise à jour")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "4":
            xv = (sh(["xray", "version"]).splitlines() or ["?"])[0][:40]
            ls = ["Panel : V1.1", "Xray  : " + xv, "Dossier : /opt/desire-panel", "Comptes : users.json", "Sauvegardes : " + P.BK]
            P.show(P.box("📌 À PROPOS", ls, w, P.BL))
            print()
            P.pause()
        else:
            msg = P.RD + "Choix invalide" + P.X


# ---------- v2 : paramètres étendus ----------
DEFAULT_RAW = "https://raw.githubusercontent.com/dcompaore188-cyber/desire-panel/main"


def settings(w, P):
    msg = ""
    while True:
        c = P.load_cfg()
        q = c.get("ssh_quota", 0)
        stl = "barre à gauche" if c.get("ui_style", "full") == "side" else "cadre complet"
        lines = [f"🔗 Domaine : {P.GR}{c['domain']}{P.X}",
                 f"🔖 Titre : {P.GR}{c['title']}{P.X}",
                 f"⏰ Durée par défaut : {P.GR}{c.get('default_days', 30)} j{P.X}",
                 f"🔒 SSH par défaut : {P.GR}{c.get('ssh_limit', 2)} appareil(s), {str(q) + ' Go' if q else 'illimité'}{P.X}",
                 f"🎨 Affichage : {P.GR}{stl}{P.X}", "",
                 f"{P.NU}[01]{P.X} 🔗 Changer le domaine",
                 f"{P.NU}[02]{P.X} 🔖 Changer le titre",
                 f"{P.NU}[03]{P.X} ⏰ Durée par défaut",
                 f"{P.NU}[04]{P.X} 🔒 Valeurs SSH par défaut",
                 f"{P.NU}[05]{P.X} 🎨 Affichage du panel",
                 f"{P.NU}[06]{P.X} 🔄 Mise à jour depuis GitHub",
                 f"{P.NU}[07]{P.X} 📌 À propos",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🔩 PARAMÈTRES", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch == "1":
            v = P.ask("Nouveau domaine : ").lower()
            if "." in v and re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", v):
                c["domain"] = v
                save_cfg(P, c)
                msg = P.res(True, "Domaine mis à jour (dans les liens générés seulement)")
            else:
                msg = P.RD + "Domaine invalide" + P.X
        elif ch == "2":
            v = P.ask("Nouveau titre (ex. DÉSIRÉ DIGITAL) : ")
            words = v.upper().split()
            if words and len(v) <= 16:
                c["title"] = "   ".join(" ".join(x) for x in words)
                save_cfg(P, c)
                msg = P.res(True, "Titre mis à jour")
            else:
                msg = P.RD + "Titre invalide (16 caractères maximum)" + P.X
        elif ch == "3":
            v = P.ask("Durée par défaut en jours (0 = illimité) : ")
            if v.isdigit() and int(v) <= 3650:
                c["default_days"] = int(v)
                save_cfg(P, c)
                msg = P.res(True, "Durée par défaut mise à jour")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "4":
            a = P.ask(f"Appareils par défaut (1 à 20) [{c.get('ssh_limit', 2)}] : ") or str(c.get("ssh_limit", 2))
            b = P.ask(f"Quota par défaut en Go (0 = illimité) [{c.get('ssh_quota', 0)}] : ") or str(c.get("ssh_quota", 0))
            if a.isdigit() and 1 <= int(a) <= 20 and b.isdigit() and int(b) <= 100000:
                c["ssh_limit"] = int(a)
                c["ssh_quota"] = int(b)
                save_cfg(P, c)
                msg = P.res(True, "Valeurs SSH par défaut mises à jour")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "5":
            import ui
            ui.menu(w, P)
        elif ch == "6":
            url = c.get("repo_raw", DEFAULT_RAW).rstrip("/") + "/install.sh"
            if P.ask("Mettre à jour le panel depuis GitHub ? Comptes et réglages conservés (oui/non) : ").lower() in ("oui", "o"):
                P.show([P.OR + "Mise à jour en cours..." + P.X, ""])
                rc = subprocess.run(["bash", "-c", 'bash <(curl -fsSL "$1") --update', "_", url]).returncode
                print()
                P.pause()
                msg = P.res(rc == 0, "Mise à jour terminée : quitte (0) puis relance AMD" if rc == 0 else "Échec de la mise à jour")
        elif ch == "7":
            xv = (sh(["xray", "version"]).splitlines() or ["?"])[0][:40]
            ls = ["Panel : V1.2", "Xray  : " + xv, "Dossier : /opt/desire-panel", "Comptes : users.json", "Sauvegardes : " + P.BK,
                  "Dépôt : " + c.get("repo_raw", DEFAULT_RAW)]
            P.show(P.box("📌 À PROPOS", ls, w, P.BL))
            print()
            P.pause()
        else:
            msg = P.RD + "Choix invalide" + P.X


def settings(w, P):
    import domain
    domain.settings(w, P)
