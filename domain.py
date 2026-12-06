import json, os, re, shutil, subprocess, time
import tools as T

NG = "/etc/nginx/sites-available/default"
ACME = "/etc/nginx/conf.d/desire-acme.conf"
HOST = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?")


def valid(d):
    return "." in d and bool(HOST.fullmatch(d))


def find_block(t, old):
    ms = list(re.finditer(r"server_name\s+" + re.escape(old) + r"\s*;", t))
    if len(ms) != 1:
        return None
    pos = ms[0].start()
    starts = [x.start() for x in re.finditer(r"\bserver\s*\{", t[:pos])]
    if not starts:
        return None
    s = starts[-1]
    depth = 0
    for j in range(t.index("{", s), len(t)):
        if t[j] == "{":
            depth += 1
        elif t[j] == "}":
            depth -= 1
            if depth == 0:
                return s, j + 1
    return None


def rewrite(block, old, new, cert=None, key=None):
    b = re.sub(r"(server_name\s+)" + re.escape(old) + r"(\s*;)", lambda m: m.group(1) + new + m.group(2), block)
    if cert:
        b = re.sub(r"(ssl_certificate\s+)[^;]+;", lambda m: m.group(1) + cert + ";", b)
        b = re.sub(r"(ssl_certificate_key\s+)[^;]+;", lambda m: m.group(1) + key + ";", b)
    if "acme-challenge" not in b:
        loc = "\n    location ^~ /.well-known/acme-challenge/ { root /var/www/certbot; default_type \"text/plain\"; }"
        b = re.sub(r"(server_name\s+" + re.escape(new) + r"\s*;)", lambda m: m.group(1) + loc, b, count=1)
    return b


def write_acme(new):
    l6 = "    listen [::]:80;\n" if os.path.exists("/proc/net/if_inet6") else ""
    txt = ("# desire-panel : défi Let's Encrypt\n"
           "server {\n    listen 80;\n" + l6 +
           "    server_name " + new + ";\n"
           "    location ^~ /.well-known/acme-challenge/ { root /var/www/certbot; default_type \"text/plain\"; }\n"
           "    location / { return 404; }\n}\n")
    open(ACME, "w").write(txt)


def get_cert(new):
    os.makedirs("/var/www/certbot", exist_ok=True)
    subprocess.run(["certbot", "certonly", "--webroot", "-w", "/var/www/certbot", "-d", new, "--non-interactive",
                    "--agree-tos", "--register-unsafely-without-email", "--deploy-hook", "systemctl reload nginx"],
                   capture_output=True, text=True)
    live = "/etc/letsencrypt/live/" + new
    return os.path.exists(live + "/fullchain.pem"), live


def nginx_ok():
    return subprocess.run(["nginx", "-t"], capture_output=True).returncode == 0


def change(w, P, new):
    c = P.load_cfg()
    old = c["domain"]
    if new == old:
        return False, "C'est déjà le domaine actuel"
    t = open(NG).read()
    fb = find_block(t, old)
    if not fb:
        return False, "Domaine actuel introuvable dans Nginx : utilise le mode liens seulement"
    os.makedirs(P.BK, exist_ok=True)
    bak = P.BK + "/nginx-default.domain-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copyfile(NG, bak)
    print(P.DM + "1/4 Préparation du défi Let's Encrypt..." + P.X)
    write_acme(new)
    if not nginx_ok():
        os.remove(ACME)
        return False, "Test Nginx échoué : rien n'a changé"
    T.sh(["systemctl", "reload", "nginx"])
    print(P.DM + "2/4 Demande du certificat (jusqu'à 30 secondes)..." + P.X)
    ok = False
    live = ""
    if shutil.which("certbot"):
        ok, live = get_cert(new)
    cert = key = None
    if ok:
        cert, key = live + "/fullchain.pem", live + "/privkey.pem"
        print(P.GR + "Certificat obtenu" + P.X)
    else:
        print(P.OR + "Certificat refusé (le DNS de " + new + " pointe-t-il vers ce serveur ?)" + P.X)
        if P.ask("Continuer avec le certificat actuel ? Cloudflare doit être en SSL Full (oui/non) : ").lower() not in ("oui", "o"):
            try:
                os.remove(ACME)
            except Exception:
                pass
            T.sh(["systemctl", "reload", "nginx"])
            return False, "Annulé : rien n'a changé"
    print(P.DM + "3/4 Mise à jour de Nginx..." + P.X)
    s, e = fb
    open(NG, "w").write(t[:s] + rewrite(t[s:e], old, new, cert, key) + t[e:])
    if not nginx_ok():
        shutil.copyfile(bak, NG)
        T.sh(["systemctl", "reload", "nginx"])
        return False, "Test Nginx échoué : configuration restaurée"
    T.sh(["systemctl", "reload", "nginx"])
    print(P.DM + "4/4 Mise à jour des liens..." + P.X)
    c["domain_prev"] = old
    c["domain"] = new
    T.save_cfg(P, c)
    return True, "Domaine changé partout" + ("" if ok else " (certificat actuel conservé)")


def domain_menu(w, P):
    new = P.ask("Nouveau domaine : ").strip().lower()
    if not valid(new):
        return P.RD + "Domaine invalide" + P.X
    m = P.ask("Mode : [1] partout (Nginx + certificat + liens)  [2] liens seulement  [1] : ").strip() or "1"
    if m == "2":
        c = P.load_cfg()
        c["domain"] = new
        T.save_cfg(P, c)
        return P.res(True, "Domaine mis à jour (liens seulement)")
    if m != "1":
        return P.RD + "Choix invalide" + P.X
    info = ["• Le DNS de " + new + " doit pointer vers ce serveur",
            "  (Cloudflare : nuage orange, SSL Full, gRPC activé).",
            "• Sinon le certificat sera refusé.",
            "• Les anciens liens marchent tant que l'ancien",
            "  domaine existe encore chez Cloudflare.",
            "• Nginx est sauvegardé et restauré si le test échoue."]
    P.show(P.box("🌐 CHANGER LE DOMAINE", info, w, P.BL))
    if P.ask("Continuer ? (oui/non) : ").lower() not in ("oui", "o"):
        return P.DM + "Annulé" + P.X
    ok, msg = change(w, P, new)
    return P.res(ok, msg)


def prefix_menu(P):
    c = P.load_cfg()
    cur = c.get("link_prefix", "")
    v = P.ask(f"Préfixe des liens (- = aucun, Entrée = inchangé) [{cur or 'aucun'}] : ").strip()
    if v == "":
        return P.DM + "Inchangé" + P.X
    if v == "-":
        c["link_prefix"] = ""
        T.save_cfg(P, c)
        return P.res(True, "Préfixe supprimé")
    if not re.fullmatch(r"[A-Za-z0-9 _-]{1,20}", v):
        return P.RD + "Préfixe invalide (1 à 20 : lettres, chiffres, espace, - _)" + P.X
    c["link_prefix"] = v
    T.save_cfg(P, c)
    return P.res(True, "Préfixe enregistré : les liens afficheront " + v + "-nom-protocole")


def settings(w, P):
    import ui
    msg = ""
    while True:
        c = P.load_cfg()
        q = c.get("ssh_quota", 0)
        stl = "barre à gauche" if c.get("ui_style", "full") == "side" else "cadre complet"
        lines = [f"🔗 Domaine : {P.GR}{c['domain']}{P.X}",
                 f"📛 Préfixe des liens : {P.GR}{c.get('link_prefix') or 'aucun'}{P.X}",
                 f"🔖 Titre : {P.GR}{c['title']}{P.X}",
                 f"⏰ Durée par défaut : {P.GR}{c.get('default_days', 30)} j{P.X}",
                 f"🔒 SSH par défaut : {P.GR}{c.get('ssh_limit', 2)} appareil(s), {str(q) + ' Go' if q else 'illimité'}{P.X}",
                 f"🎨 Affichage : {P.GR}{stl}{P.X}", "",
                 f"{P.NU}[01]{P.X} 🔗 Changer le domaine",
                 f"{P.NU}[02]{P.X} 📛 Préfixe des liens",
                 f"{P.NU}[03]{P.X} 🔖 Changer le titre",
                 f"{P.NU}[04]{P.X} ⏰ Durée par défaut",
                 f"{P.NU}[05]{P.X} 🔒 Valeurs SSH par défaut",
                 f"{P.NU}[06]{P.X} 🎨 Affichage du panel",
                 f"{P.NU}[07]{P.X} 🔄 Mise à jour depuis GitHub",
                 f"{P.NU}[08]{P.X} 📌 À propos",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🔩 PARAMÈTRES", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch == "1":
            msg = domain_menu(w, P)
        elif ch == "2":
            msg = prefix_menu(P)
        elif ch == "3":
            v = P.ask("Nouveau titre (ex. DÉSIRÉ DIGITAL) : ")
            words = v.upper().split()
            if words and len(v) <= 16:
                c["title"] = "   ".join(" ".join(x) for x in words)
                T.save_cfg(P, c)
                msg = P.res(True, "Titre mis à jour")
            else:
                msg = P.RD + "Titre invalide (16 caractères maximum)" + P.X
        elif ch == "4":
            v = P.ask("Durée par défaut en jours (0 = illimité) : ")
            if v.isdigit() and int(v) <= 3650:
                c["default_days"] = int(v)
                T.save_cfg(P, c)
                msg = P.res(True, "Durée par défaut mise à jour")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "5":
            a = P.ask(f"Appareils par défaut (1 à 20) [{c.get('ssh_limit', 2)}] : ") or str(c.get("ssh_limit", 2))
            b = P.ask(f"Quota par défaut en Go (0 = illimité) [{c.get('ssh_quota', 0)}] : ") or str(c.get("ssh_quota", 0))
            if a.isdigit() and 1 <= int(a) <= 20 and b.isdigit() and int(b) <= 100000:
                c["ssh_limit"] = int(a)
                c["ssh_quota"] = int(b)
                T.save_cfg(P, c)
                msg = P.res(True, "Valeurs SSH par défaut mises à jour")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "6":
            ui.menu(w, P)
        elif ch == "7":
            url = c.get("repo_raw", T.DEFAULT_RAW).rstrip("/") + "/install.sh"
            if P.ask("Mettre à jour le panel depuis GitHub ? Comptes et réglages conservés (oui/non) : ").lower() in ("oui", "o"):
                P.show([P.OR + "Mise à jour en cours..." + P.X, ""])
                rc = subprocess.run(["bash", "-c", 'bash <(curl -fsSL "$1") --update', "_", url]).returncode
                print()
                P.pause()
                msg = P.res(rc == 0, "Mise à jour terminée : quitte (0) puis relance AMD" if rc == 0 else "Échec de la mise à jour")
        elif ch == "8":
            xv = (T.sh(["xray", "version"]).splitlines() or ["?"])[0][:40]
            ls = ["Panel : V1.3", "Xray  : " + xv, "Dossier : /opt/desire-panel", "Comptes : users.json",
                  "Sauvegardes : " + P.BK, "Dépôt : " + c.get("repo_raw", T.DEFAULT_RAW)]
            P.show(P.box("📌 À PROPOS", ls, w, P.BL))
            print()
            P.pause()
        else:
            msg = P.RD + "Choix invalide" + P.X
