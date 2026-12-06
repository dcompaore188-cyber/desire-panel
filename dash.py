import datetime, os, shutil, sys, time
import tools as T
import ui

WIDGETS = [("live", "📈 État en direct"), ("ssh", "🔒 SSH en ligne"),
           ("exp", "⌛ Bientôt expirés"), ("top", "🏆 Top consommation")]
PM = None
_orig = None


def term():
    s = shutil.get_terminal_size((46, 24))
    return s.columns, s.lines


def cpu_pct():
    def rd():
        with open("/proc/stat") as f:
            p = f.readline().split()[1:]
        v = list(map(int, p))
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        return sum(v), idle
    try:
        t1, i1 = rd()
        time.sleep(0.15)
        t2, i2 = rd()
        d = t2 - t1
        return max(0.0, min(100.0, 100.0 * (1 - (i2 - i1) / d))) if d > 0 else 0.0
    except Exception:
        return 0.0


def barc(P, pct, n):
    f = int(max(0, min(100, pct)) / 100 * n + 0.5)
    c = P.GR if pct < 60 else (P.OR if pct < 85 else P.RD)
    return c + "█" * f + P.X + P.DM + "░" * (n - f) + P.X


def meter(P, label, pct, txt, inner):
    lab = label + " " * max(0, 8 - ui.vlen(label))
    n = max(6, inner - ui.vlen(lab) - len(txt) - 2)
    return lab + barc(P, pct, n) + " " + txt


def w_live(P, w):
    inner = w - 4
    used, tot = P.meminfo()
    du = shutil.disk_usage("/")
    g = 1024 ** 3
    cpu = cpu_pct()
    try:
        la = os.getloadavg()[0]
    except Exception:
        la = 0.0
    lines = [meter(P, "🧠 CPU", cpu, f"{cpu:.0f}%", inner),
             meter(P, "💾 RAM", used / tot * 100 if tot else 0, f"{used}/{tot} Mo", inner),
             meter(P, "💽 Disque", du.used / du.total * 100, f"{du.used / g:.1f}/{du.total / g:.1f} Go", inner)]
    dots = []
    for lab, units in (("Xray", ("xray",)), ("Nginx", ("nginx",)), ("Bot", ("desire-panel-bot",)), ("SSH", ("ssh", "ssh.socket"))):
        ok = any(T.active(x) for x in units)
        dots.append((P.GR + "●" if ok else P.RD + "●") + P.X + " " + lab)
    lines.append("  ".join(dots))
    lines.append(f"{P.DM}Charge {la:.2f} · {os.cpu_count()} cœur(s){P.X}")
    return P.box("📈 ÉTAT EN DIRECT", lines, w, P.BL)


def w_ssh(P, w):
    try:
        import sshmod as S
    except Exception:
        return None
    names = {u["name"] for u in P.db_load()["users"] if u["proto"] == "ssh"}
    if not names:
        return None
    ss = {n: v for n, v in S.sessions().items() if n in names}
    tot = sum(len(v) for v in ss.values())
    lines = [f"🟢 {tot} connexion(s) en cours · {len(names)} compte(s)"]
    for n, v in sorted(ss.items())[:4]:
        lines.append(f"  {n[:16]} · {len(v)} appareil(s)")
    return P.box("🔒 SSH EN LIGNE", lines, w, P.BL)


def w_exp(P, w):
    soon = []
    for u in P.db_load()["users"]:
        e = u.get("expires")
        if not e or u.get("blocked"):
            continue
        try:
            d = (datetime.date.fromisoformat(e) - P.today()).days
        except Exception:
            continue
        if 0 <= d <= 3:
            soon.append((d, u))
    soon.sort(key=lambda x: x[0])
    if soon:
        lines = [f"• {u['name'][:14]:<14} {u['proto'][:5].upper():<5} {d}j" for d, u in soon[:4]]
        if len(soon) > 4:
            lines.append(P.DM + f"... et {len(soon) - 4} autre(s)" + P.X)
    else:
        lines = [P.GR + "✅ Aucun compte n'expire dans 3 jours" + P.X]
    return P.box("⌛ BIENTÔT EXPIRÉS", lines, w, P.BL)


def w_top(P, w):
    try:
        import protos as X
    except Exception:
        return None
    u = X.ujson()
    t = P.today().isoformat()
    per = {}
    for k, dv in u.get("days", {}).items():
        if k[:7] != t[:7]:
            continue
        for em, v in dv.items():
            per[em] = per.get(em, 0) + sum(v)
    rows = sorted(per.items(), key=lambda x: -x[1])[:4]
    lines = [f"{em.replace(P.MARK, '')[:16]:<16} {X.fmt(b):>9}" for em, b in rows] or [P.DM + "Aucune donnée pour l'instant" + P.X]
    return P.box("🏆 TOP CONSOMMATION (mois)", lines, w, P.BL)


FN = {"live": w_live, "ssh": w_ssh, "exp": w_exp, "top": w_top}


def screen(P):
    c = P.load_cfg()
    if not c.get("ui_fill", True):
        return _orig()
    cols, rws = term()
    w = P.ui_width()
    top = int(c.get("ui_top", 2))
    allu = P.db_load()["users"]
    nb = sum(1 for u in allu if u.get("blocked"))
    try:
        import protos as X
        sv = X.summary(P)
    except Exception:
        sv = {"on": "—", "h": "—", "a": "—", "m": "—"}
    head = [f"💻 Système : {P.GR}{P.osname()}{P.X}",
            f"⏳ Uptime  : {P.GR}{P.uptime()}{P.X}",
            f"🔗 Domaine : {P.GR}{c['domain']}{P.X}",
            f"👥 En ligne {P.GR}{sv['on']}{P.X}  📦 Total {P.WH}{len(allu)}{P.X}  ⛔ Bloqué {P.RD}{nb}{P.X}",
            f"📊 Hier {P.GR}{sv['h']}{P.X} · auj. {P.GR}{sv['a']}{P.X} · mois {P.GR}{sv['m']}{P.X}"]
    hb = P.box(c["title"], head, w, P.OR, "Panel V1.3 · Xray")
    pl = [f"{P.NU}[{n:02d}]{P.X} {ic} {nm}" for n, ic, nm in P.PROTO]
    pl.append(f"{P.NU}[05]{P.X} 🔒 SSH")
    pb = P.box("PROTOCOLES & SERVICES", pl, w, P.BL)
    tl = [f"{P.NU}[{n:02d}]{P.X} {ic} {nm}" for n, ic, nm in P.TOOLS]
    tl.append(f"{P.NU}[00]{P.X} 🚪 Quitter")
    tb = P.box("OUTILS & ADMINISTRATION", tl, w, P.BL)
    foot = P.DM + "🕒 " + time.strftime("%H:%M · %d/%m/%Y") + P.X
    avail = rws - top - len(hb) - len(pb) - len(tb) - 4
    blocks = []
    enabled = c.get("ui_widgets", [k for k, _ in WIDGETS])
    for key, _ in WIDGETS:
        if key not in enabled:
            continue
        try:
            b = FN[key](P, w)
        except Exception:
            b = None
        if b and len(b) <= avail:
            blocks.append(b)
            avail -= len(b)
    lines = [""] * top + hb + pb + tb
    for b in blocks:
        lines += b
    lines += [""] * max(0, avail) + [foot]
    return "\n".join(lines), w


def _show(P):
    def show(lines):
        top = int(P.load_cfg().get("ui_top", 2))
        sys.stdout.write("\033[2J\033[H" + "\n" * top + "\n".join(lines) + "\n")
        sys.stdout.flush()
    return show


def menu(w, P):
    msg = ""
    while True:
        c = P.load_cfg()
        ui._C["t"] = 0.0
        cols, rws = term()
        stl = "barre à gauche" if c.get("ui_style", "full") == "side" else "cadre complet"
        cal = "actif (" + str(len(ui.CAL)) + " icônes)" if ui.CAL else "inactif"
        wl = c.get("ui_widgets", [k for k, _ in WIDGETS])
        lines = [f"🎨 Style : {P.GR}{stl}{P.X}",
                 f"📐 Largeur : {P.GR}{c.get('ui_width', 'auto')}{P.X} (écran : {cols}×{rws})",
                 f"😀 Emojis : {P.GR}{'oui' if c.get('ui_emoji', True) else 'non'}{P.X}",
                 f"🎯 Calibrage : {P.GR}{cal}{P.X}",
                 f"🔼 Marge haute : {P.GR}{c.get('ui_top', 2)} ligne(s){P.X}",
                 f"📺 Plein écran : {P.GR}{'oui' if c.get('ui_fill', True) else 'non'}{P.X}",
                 f"🧩 Widgets : {P.GR}{len(wl)}/{len(WIDGETS)}{P.X}", "",
                 f"{P.NU}[01]{P.X} 🎨 Changer le style",
                 f"{P.NU}[02]{P.X} 📐 Choisir la largeur",
                 f"{P.NU}[03]{P.X} 😀 Emojis oui / non",
                 f"{P.NU}[04]{P.X} 🎯 Recalibrer les icônes",
                 f"{P.NU}[05]{P.X} 🔼 Marge haute",
                 f"{P.NU}[06]{P.X} 📺 Plein écran oui / non",
                 f"{P.NU}[07]{P.X} 🧩 Choisir les widgets",
                 f"{P.NU}[08]{P.X} 🔍 Aperçu du menu",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🎨 AFFICHAGE", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        ch = P.ask("Choix > ").lstrip("0") or "0"
        if ch == "0":
            return
        if ch == "1":
            c["ui_style"] = "side" if c.get("ui_style", "full") == "full" else "full"
            T.save_cfg(P, c)
            msg = P.res(True, "Style : " + ("barre à gauche" if c["ui_style"] == "side" else "cadre complet"))
        elif ch == "2":
            v = P.ask("Largeur (auto, ou un nombre de 28 à 80) [auto] : ").strip().lower() or "auto"
            if v == "auto":
                c["ui_width"] = "auto"
            elif v.isdigit() and 28 <= int(v) <= 80:
                c["ui_width"] = int(v)
            else:
                msg = P.RD + "Valeur invalide" + P.X
                continue
            T.save_cfg(P, c)
            msg = P.res(True, "Largeur mise à jour")
        elif ch == "3":
            c["ui_emoji"] = not c.get("ui_emoji", True)
            T.save_cfg(P, c)
            msg = P.res(True, "Emojis : " + ("oui" if c["ui_emoji"] else "non"))
        elif ch == "4":
            print(P.DM + "Mesure en cours..." + P.X)
            ok = ui.calibrate()
            msg = P.res(ok, ("Icônes calibrées (" + str(len(ui.CAL)) + ")") if ok else "Ton terminal ne répond pas à la mesure : choisis le style barre à gauche")
        elif ch == "5":
            v = P.ask("Marge haute en lignes (0 à 6) [2] : ").strip() or "2"
            if v.isdigit() and 0 <= int(v) <= 6:
                c["ui_top"] = int(v)
                T.save_cfg(P, c)
                msg = P.res(True, "Marge haute : " + v + " ligne(s)")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "6":
            c["ui_fill"] = not c.get("ui_fill", True)
            T.save_cfg(P, c)
            msg = P.res(True, "Plein écran : " + ("oui" if c["ui_fill"] else "non"))
        elif ch == "7":
            for i, (k, lab) in enumerate(WIDGETS, 1):
                print(f"[{i}] {lab} : {'oui' if k in wl else 'non'}")
            v = P.ask("Numéro à activer ou désactiver : ").strip()
            if v.isdigit() and 1 <= int(v) <= len(WIDGETS):
                k = WIDGETS[int(v) - 1][0]
                wl = [x for x in wl if x != k] if k in wl else wl + [k]
                c["ui_widgets"] = wl
                T.save_cfg(P, c)
                msg = P.res(True, "Widgets mis à jour")
            else:
                msg = P.RD + "Valeur invalide" + P.X
        elif ch == "8":
            txt, _w = P.screen()
            sys.stdout.write("\033[2J\033[H" + txt + "\n")
            sys.stdout.flush()
            P.pause()
        else:
            msg = P.RD + "Choix invalide" + P.X


def install(P):
    global PM, _orig
    PM = P
    _orig = P.screen
    P.screen = lambda: screen(P)
    P.show = _show(P)
    ui.menu = menu
