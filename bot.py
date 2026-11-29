#!/usr/bin/env python3
import datetime, glob, html, json, os, re, secrets, shutil, sys, threading, time, urllib.error, urllib.request, uuid
sys.path.insert(0, "/opt/desire-panel")
import panel as P
import protos as X
import tools as T
import botmenu as BM

LOCK = threading.RLock()
ST = {}
ANSI = re.compile(r"\033\[[0-9;]*m")
LABEL = {"vless": "🔵 VLESS", "vmess": "🟣 VMess", "trojan": "🟠 Trojan", "ss": "🟢 Shadowsocks"}


def esc(s):
    return html.escape(str(s))


def clean(s):
    return ANSI.sub("", s)


def B(t, d):
    return {"text": t, "callback_data": d}


def api(method, **params):
    tok = BM.bload()["token"]
    if not tok:
        return {"ok": False}
    req = urllib.request.Request("https://api.telegram.org/bot" + tok + "/" + method,
                                 data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=params.get("timeout", 0) + 20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except Exception:
            return {"ok": False}
    except Exception:
        return {"ok": False}


def send(chat, text, kb=None):
    p = {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
    if kb:
        p["reply_markup"] = {"inline_keyboard": kb}
    return api("sendMessage", **p)


def edit(chat, mid, text, kb=None):
    p = {"chat_id": chat, "message_id": mid, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
    if kb:
        p["reply_markup"] = {"inline_keyboard": kb}
    r = api("editMessageText", **p)
    if not r.get("ok") and "not modified" not in str(r.get("description", "")):
        send(chat, text, kb)


def notify(text, kb=None):
    for a in BM.bload()["admins"]:
        send(a, text, kb)


def head():
    used, tot = P.meminfo()
    du = shutil.disk_usage("/")
    g = 1024 ** 3
    allu = P.db_load()["users"]
    s = X.summary(P)
    try:
        la = os.getloadavg()[0]
    except Exception:
        la = 0.0
    return (f"💎 <b>DÉSIRÉ DIGITAL</b>\n💻 {esc(P.osname())}\n"
            f"💾 RAM {used}/{tot} Mo · 🧠 charge {la:.2f}\n"
            f"💽 {du.used / g:.1f}/{du.total / g:.1f} Go · ⏳ {esc(P.uptime())}\n"
            f"👥 En ligne {s['on']} · 📦 Total {len(allu)} · ⛔ Bloqués {sum(1 for u in allu if u.get('blocked'))}\n"
            f"📊 Hier {s['h']} · auj. {s['a']} · mois {s['m']}")


def main_kb():
    return [[B("🟣 VMess", "p:vmess"), B("🔵 VLESS", "p:vless")],
            [B("🟠 Trojan", "p:trojan"), B("🟢 Shadowsocks", "p:ss")],
            [B("👥 Utilisateurs", "u:m"), B("📊 Consommation", "c:m")],
            [B("💻 Système", "s:m"), B("🔧 Services", "v:m")],
            [B("💾 Sauvegardes", "b:m"), B("🔩 Paramètres", "g:m")],
            [B("🔒 SSH", "ssh:m"), B("🎁 Test 24h", "t:m")],
            [B("🔄 Actualiser", "m:m")]]


def proto_screen(proto):
    us = X.plist(P, proto)
    act = sum(1 for u in us if P.status(u) == "actif")
    t = f"{LABEL[proto]}\n👥 {len(us)} compte(s) · {act} actif(s)"
    kb = [[B("➕ Créer", "pc:" + proto), B("📋 Lister", "pl:" + proto)],
          [B("⏳ Prolonger", "pe:" + proto), B("❌ Supprimer", "pd:" + proto)],
          [B("⛔ Bloquer / débloquer", "pb:" + proto)],
          [B("🔗 Liens", "pk:" + proto), B("🔄 Synchroniser", "ps:" + proto)],
          [B("« Retour", "m:m")]]
    return t, kb


def pick_kb(proto, act):
    rows, row = [], []
    for u in X.plist(P, proto)[:40]:
        row.append(B(f"{u['name']} · {P.status(u)}", f"{act}:{proto}:{u['name']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([B("« Retour", "p:" + proto)])
    return rows


def find(proto, name):
    for u in X.plist(P, proto):
        if u["name"] == name:
            return u
    return None


def send_links(chat, u):
    txt = f"👤 <b>{esc(u['name'])}</b> · {P.status(u)} · {P.dl(u)}\n"
    for lab, lk in X.links(P, u):
        txt += f"\n<b>{esc(lab)}</b>\n<code>{esc(lk)}</code>\n"
    send(chat, txt, [[B("« Menu", "m:m")]])


def create_user(proto, name, days):
    u = {"name": name, "proto": proto, "created": P.today().isoformat(),
         "expires": (P.today() + datetime.timedelta(days=days)).isoformat() if days else None, "blocked": False}
    if proto in ("vless", "vmess"):
        u["uuid"] = str(uuid.uuid4())
    else:
        u["pw"] = secrets.token_urlsafe(12)
    ok, m = X.change(P, proto, lambda d: d["users"].append(u))
    return ok, m, u


def extend_user(proto, name, days):
    def f(x):
        e = x.get("expires")
        base = max(P.today(), datetime.date.fromisoformat(e)) if e else P.today()
        x["expires"] = (base + datetime.timedelta(days=days)).isoformat()
    return X.change(P, proto, X.upd(proto, name, f))


# ---------- utilisateurs ----------
def users_screen():
    us = P.db_load()["users"]
    cnt = {s: sum(1 for u in us if P.status(u) == s) for s in ("actif", "bloqué", "expiré")}
    t = f"👥 <b>Utilisateurs</b>\n{len(us)} compte(s) · ✅ {cnt['actif']} · ⛔ {cnt['bloqué']} · ⌛ {cnt['expiré']}"
    kb = [[B("📋 Tous", "u:all"), B("⛔ Bloqués", "u:bl")],
          [B("⌛ Expirés", "u:ex"), B("🧹 Nettoyer les expirés", "u:cl")],
          [B("« Retour", "m:m")]]
    return t, kb


def users_list(flt):
    st = {"all": None, "bl": "bloqué", "ex": "expiré"}[flt]
    sel = [u for u in P.db_load()["users"] if st is None or P.status(u) == st]
    rows = [f"{u['proto'][:5].upper()} {esc(u['name'])} — {P.status(u)} — {P.dl(u)}" for u in sel[:40]]
    return "📋 <b>Comptes</b>\n" + ("\n".join(rows) if rows else "Aucun compte") + (f"\n… et {len(sel) - 40} autre(s)" if len(sel) > 40 else "")


def do_clean():
    d = P.db_load()
    old = json.loads(json.dumps(d))
    exp = [u for u in d["users"] if P.status(u) == "expiré"]
    if not exp:
        return "Aucun compte expiré"
    d["users"] = [u for u in d["users"] if P.status(u) != "expiré"]
    P.db_save(d)
    for ok, m in X.autosync_all(P):
        if not ok:
            P.db_save(old)
            return "❌ " + esc(m)
    return f"✅ {len(exp)} compte(s) supprimé(s)"


# ---------- consommation / système ----------
def conso_text():
    s = X.summary(P)
    u = X.ujson()
    t = P.today().isoformat()
    per = {}
    for k, dv in u.get("days", {}).items():
        if k[:7] != t[:7]:
            continue
        for em, v in dv.items():
            a = per.setdefault(em, [0, 0])
            a[0] += sum(v)
            if k == t:
                a[1] += sum(v)
    txt = f"📊 <b>Consommation</b>\nHier {s['h']} · auj. {s['a']} · mois {s['m']}\n👥 En ligne : {s['on']}\n"
    if not u.get("ok"):
        return txt + "\n<i>En attente de la première collecte.</i>"
    rows = [f"{em.replace(P.MARK, '')[:14]:<14} {X.fmt(to):>8} {X.fmt(mo):>8}" for em, (mo, to) in sorted(per.items(), key=lambda x: -x[1][0])[:10]]
    if not rows:
        return txt + "\nAucune donnée"
    return txt + "\n<b>Top 10 du mois</b> (auj. / mois)\n<pre>" + esc("\n".join(rows)) + "</pre>"


def system_text():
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
    rows = []
    for ln in T.sh(["ps", "-eo", "pcpu=,rss=,comm=", "--sort=-pcpu"]).splitlines()[:5]:
        f = ln.split(None, 2)
        if len(f) == 3:
            rows.append(f"{f[2][:14]:<14} {f[0]:>5}% {int(f[1]) // 1024:>4} Mo")
    return (f"💻 <b>Système</b>\n🧠 Charge {la[0]:.2f} · {la[1]:.2f} · {la[2]:.2f} ({os.cpu_count()} cœur)\n"
            f"💾 RAM {used}/{tot} Mo · 🔁 Swap {swu}/{swt} Mo\n💽 Disque {du.used / g:.1f}/{du.total / g:.1f} Go\n"
            f"⏳ Uptime {esc(P.uptime())}\n\n<b>Top 5 CPU</b>\n<pre>" + esc("\n".join(rows)) + "</pre>")


# ---------- services ----------
def services_screen():
    lines = [("🟢 " if any(T.active(u) for u in units) else "🔴 ") + lab for lab, units in T.SV]
    kb = [[B("🔄 Redémarrer Xray", "v:rx"), B("🔃 Recharger Nginx", "v:rn")],
          [B("🔄 Panel web", "v:rp")],
          [B("📜 Logs Xray", "v:lx"), B("📜 Erreurs Nginx", "v:ln")],
          [B("« Retour", "m:m")]]
    return "🔧 <b>Services</b>\n" + "\n".join(lines), kb


def logs_text(cmd, title):
    out = []
    for ln in T.sh(cmd).splitlines()[-18:]:
        ln = re.sub(r"^\w{3} +\d+ [\d:]+ \S+ \S+: ", "", ln)
        ln = T.UU.sub("<uuid>", ln)
        ln = re.sub(r"client: [^,]+", "client: IP", ln)
        ln = re.sub(r"from [^ ]+ ", "from IP ", ln)
        ln = re.sub(r"/[0-9a-f]{12}(?=[/ \"?])", "/…", ln)
        out.append(ln[:120])
    return "<b>" + title + "</b> (UUID et IP masqués)\n<pre>" + esc("\n".join(out)) + "</pre>"


# ---------- sauvegardes ----------
def backups_screen():
    return "💾 <b>Sauvegardes</b>", [[B("💾 Créer", "b:mk"), B("📋 Lister", "b:ls")], [B("📥 Restaurer", "b:rs")], [B("« Retour", "m:m")]]


def sets_list(n=9):
    return sorted(glob.glob(P.BK + "/panel-*/"))[-n:]


def sid(s):
    return os.path.basename(s.rstrip("/"))[6:]


def do_restore(src):
    safe = T.mk_backup(P, "-avant-restauration")

    def revert(msg):
        T.put(safe + "/config.json", P.XC)
        if os.path.exists(safe + "/nginx-default"):
            T.put(safe + "/nginx-default", T.NG)
        T.sh(["systemctl", "restart", "xray"])
        return "❌ " + msg

    if os.path.exists(src + "/config.json"):
        tmp = P.XC.replace(".json", ".restore-test.json")
        shutil.copyfile(src + "/config.json", tmp)
        t = T.sh(["xray", "run", "-test", "-config", tmp])
        os.remove(tmp)
        if "Configuration OK" not in t:
            return "❌ Config Xray de la sauvegarde invalide : rien n'a changé"
        T.put(src + "/config.json", P.XC)
    if os.path.exists(src + "/nginx-default"):
        T.put(src + "/nginx-default", T.NG)
        if T.sh(["nginx", "-t"]).find("successful") < 0:
            return revert("Nginx invalide : tout remis comme avant")
    for nm, dst in (("users.json", P.DB), ("panel-config.json", P.CFG)):
        if os.path.exists(src + "/" + nm):
            T.put(src + "/" + nm, dst)
    T.sh(["systemctl", "restart", "xray"])
    time.sleep(2)
    if not T.active("xray"):
        return revert("Xray ne repart pas : tout remis comme avant")
    T.sh(["systemctl", "reload", "nginx"])
    return "✅ Sauvegarde restaurée"


# ---------- paramètres ----------
def settings_screen():
    c = P.load_cfg()
    t = (f"🔩 <b>Paramètres</b>\n🔗 Domaine : {esc(c['domain'])}\n🔖 Titre : {esc(c['title'])}\n"
         f"⏰ Durée par défaut : {c.get('default_days', 30)} j\n🔔 Alertes : {'oui' if BM.bload()['alerts'] else 'non'}")
    kb = [[B("🔗 Domaine", "g:dom"), B("🔖 Titre", "g:ti")],
          [B("⏰ Durée par défaut", "g:dd"), B("🔔 Alertes", "g:al")],
          [B("« Retour", "m:m")]]
    return t, kb


# ---------- routage ----------
def on_cb(chat, mid, data):
    if data.startswith(("ssh:", "t:", "ssu:")):
        import sshbot
        sshbot.cb(chat, mid, data, sys.modules[__name__])
        return
    a = data.split(":", 2)
    k = a[0]
    x = a[1] if len(a) > 1 else ""
    y = a[2] if len(a) > 2 else ""
    if k == "m":
        ST.pop(chat, None)
        edit(chat, mid, head(), main_kb())
    elif k == "p" and x in LABEL:
        t, kb = proto_screen(x)
        edit(chat, mid, t, kb)
    elif k == "pc" and x in LABEL:
        ST[chat] = {"step": "name", "proto": x}
        send(chat, "✏️ Nom du compte ? (3 à 20 : lettres, chiffres, - _)\n/annuler pour arrêter")
    elif k == "pl" and x in LABEL:
        rows = [f"• {esc(u['name'])} — {P.status(u)} — {P.dl(u)}" for u in X.plist(P, x)[:40]]
        edit(chat, mid, LABEL[x] + "\n" + ("\n".join(rows) or "Aucun compte"), [[B("« Retour", "p:" + x)]])
    elif k in ("pe", "pd", "pb", "pk") and x in LABEL:
        if not X.plist(P, x):
            edit(chat, mid, LABEL[x] + "\nAucun compte.", [[B("« Retour", "p:" + x)]])
        else:
            edit(chat, mid, LABEL[x] + "\nChoisis un compte :", pick_kb(x, k + "2"))
    elif k == "pe2":
        ST[chat] = {"step": "extend", "proto": x, "name": y}
        send(chat, f"⏳ Combien de jours ajouter à {esc(y)} ?\n/annuler pour arrêter")
    elif k == "pd2":
        edit(chat, mid, f"Supprimer <b>{esc(y)}</b> ({LABEL[x]}) ?", [[B("✅ Oui, supprimer", "pd3:" + x + ":" + y), B("Annuler", "p:" + x)]])
    elif k == "pd3":
        ok, m = X.change(P, x, lambda d: d.__setitem__("users", [z for z in d["users"] if not (z["proto"] == x and z["name"] == y)]))
        edit(chat, mid, ("✅ " if ok else "❌ ") + esc(m), [[B("« Retour", "p:" + x)]])
    elif k == "pb2":
        ok, m = X.change(P, x, X.upd(x, y, lambda z: z.__setitem__("blocked", not z.get("blocked", False))))
        edit(chat, mid, ("✅ " if ok else "❌ ") + esc(m), [[B("« Retour", "p:" + x)]])
    elif k == "pk2":
        u = find(x, y)
        if u:
            send_links(chat, u)
    elif k == "ps" and x in LABEL:
        ok, m = X.ensure_proto(P, x)
        if ok:
            ok, m = X.sync(P, x)
        edit(chat, mid, ("✅ " if ok else "❌ ") + esc(m), [[B("« Retour", "p:" + x)]])
    elif k == "u":
        if x == "m":
            t, kb = users_screen()
            edit(chat, mid, t, kb)
        elif x in ("all", "bl", "ex"):
            edit(chat, mid, users_list(x), [[B("« Retour", "u:m")]])
        elif x == "cl":
            edit(chat, mid, "Supprimer tous les comptes expirés ?", [[B("✅ Oui", "u:cl2"), B("Annuler", "u:m")]])
        elif x == "cl2":
            edit(chat, mid, do_clean(), [[B("« Retour", "u:m")]])
    elif k == "c":
        if x == "rs":
            edit(chat, mid, "Remettre toutes les statistiques à zéro ?", [[B("✅ Oui", "c:rs2"), B("Annuler", "c:m")]])
        else:
            if x == "rs2":
                try:
                    os.remove(X.USAGE)
                except Exception:
                    pass
            edit(chat, mid, conso_text(), [[B("🧹 Remise à zéro", "c:rs"), B("🔄", "c:m")], [B("« Menu", "m:m")]])
    elif k == "s":
        edit(chat, mid, system_text(), [[B("🔄 Actualiser", "s:m"), B("« Menu", "m:m")]])
    elif k == "v":
        bk = [[B("« Retour", "v:m")]]
        if x == "m":
            t, kb = services_screen()
            edit(chat, mid, t, kb)
        elif x == "rx":
            edit(chat, mid, "⏳ Redémarrage de Xray...")
            edit(chat, mid, esc(clean(T.restart_xray(P))), bk)
        elif x == "rn":
            edit(chat, mid, esc(clean(T.reload_nginx(P))), bk)
        elif x == "rp":
            T.sh(["systemctl", "restart", "panel-web"])
            edit(chat, mid, "✅ Panel web redémarré" if T.active("panel-web") else "❌ Panel web arrêté", bk)
        elif x == "lx":
            edit(chat, mid, logs_text(["journalctl", "-u", "xray", "-n", "40", "--no-pager"], "Logs Xray"), bk)
        elif x == "ln":
            edit(chat, mid, logs_text(["tail", "-n", "40", "/var/log/nginx/error.log"], "Erreurs Nginx"), bk)
    elif k == "b":
        bk = [[B("« Retour", "b:m")]]
        if x == "m":
            t, kb = backups_screen()
            edit(chat, mid, t, kb)
        elif x == "mk":
            T.mk_backup(P)
            edit(chat, mid, "✅ Sauvegarde créée (Xray, Nginx, comptes, réglages)", bk)
        elif x == "ls":
            rows = [f"• {T.label(s)}" for s in sets_list(10)]
            edit(chat, mid, "📋 <b>Sauvegardes</b>\n" + ("\n".join(rows) or "Aucune"), bk)
        elif x == "rs":
            ss = sets_list()
            if not ss:
                edit(chat, mid, "Aucune sauvegarde", bk)
            else:
                edit(chat, mid, "📥 Restaurer laquelle ?", [[B(T.label(s), "b:r1:" + sid(s))] for s in ss] + bk)
        elif x == "r1":
            edit(chat, mid, "Restaurer cette sauvegarde ? Xray sera redémarré.", [[B("✅ Oui, restaurer", "b:r2:" + y), B("Annuler", "b:m")]])
        elif x == "r2":
            src = P.BK + "/panel-" + y
            edit(chat, mid, "⏳ Restauration en cours...")
            edit(chat, mid, do_restore(src) if os.path.isdir(src) else "❌ Sauvegarde introuvable", bk)
    elif k == "g":
        if x == "m":
            t, kb = settings_screen()
            edit(chat, mid, t, kb)
        elif x == "al":
            d = BM.bload()
            d["alerts"] = not d["alerts"]
            BM.bsave(d)
            t, kb = settings_screen()
            edit(chat, mid, t, kb)
        elif x in ("dom", "ti", "dd"):
            ST[chat] = {"step": "set_" + x}
            send(chat, {"dom": "🔗 Nouveau domaine ?", "ti": "🔖 Nouveau titre ? (16 caractères maximum)", "dd": "⏰ Durée par défaut en jours ? (0 = illimité)"}[x] + "\n/annuler pour arrêter")


def on_text(chat, text):
    t = text.strip()
    back = [[B("« Menu", "m:m")]]
    if t in ("/start", "/menu"):
        ST.pop(chat, None)
        send(chat, head(), main_kb())
        return
    if t == "/annuler":
        ST.pop(chat, None)
        send(chat, "Annulé.", back)
        return
    s = ST.get(chat)
    if not s:
        send(chat, "Utilise /menu pour ouvrir le panel.")
        return
    if str(s.get("step", "")).startswith("ssh_"):
        import sshbot
        sshbot.text(chat, t, s, sys.modules[__name__])
        return
    st = s["step"]
    if st == "name":
        if not re.fullmatch(r"[A-Za-z0-9_-]{3,20}", t):
            send(chat, "Nom invalide (3 à 20 : lettres, chiffres, - _). Réessaie ou /annuler")
        elif any(u["name"].lower() == t.lower() for u in P.db_load()["users"]):
            send(chat, "Ce nom existe déjà. Réessaie ou /annuler")
        else:
            s["name"] = t
            s["step"] = "days"
            send(chat, f"⏰ Durée en jours ? (0 = illimité, - = {P.load_cfg().get('default_days', 30)} par défaut)")
    elif st == "days":
        v = str(P.load_cfg().get("default_days", 30)) if t == "-" else t
        if not v.isdigit():
            send(chat, "Envoie un nombre de jours, ou /annuler")
            return
        ST.pop(chat, None)
        send(chat, "⏳ Application sur Xray, quelques secondes...")
        ok, m, u = create_user(s["proto"], s["name"], int(v))
        if ok:
            send_links(chat, u)
        else:
            send(chat, "❌ " + esc(m), back)
    elif st == "extend":
        if not t.isdigit() or int(t) == 0:
            send(chat, "Envoie un nombre de jours (plus grand que 0), ou /annuler")
            return
        ST.pop(chat, None)
        ok, m = extend_user(s["proto"], s["name"], int(t))
        send(chat, ("✅ " if ok else "❌ ") + esc(m), back)
    elif st == "set_dom":
        v = t.lower()
        if "." in v and re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", v):
            c = P.load_cfg()
            c["domain"] = v
            T.save_cfg(P, c)
            ST.pop(chat, None)
            send(chat, "✅ Domaine mis à jour (dans les liens générés seulement)", back)
        else:
            send(chat, "Domaine invalide. Réessaie ou /annuler")
    elif st == "set_ti":
        words = t.upper().split()
        if words and len(t) <= 16:
            c = P.load_cfg()
            c["title"] = "   ".join(" ".join(x) for x in words)
            T.save_cfg(P, c)
            ST.pop(chat, None)
            send(chat, "✅ Titre mis à jour", back)
        else:
            send(chat, "Titre invalide (16 caractères maximum). Réessaie ou /annuler")
    elif st == "set_dd":
        if t.isdigit() and int(t) <= 3650:
            c = P.load_cfg()
            c["default_days"] = int(t)
            T.save_cfg(P, c)
            ST.pop(chat, None)
            send(chat, "✅ Durée par défaut mise à jour", back)
        else:
            send(chat, "Valeur invalide. Réessaie ou /annuler")


def handle(up):
    adm = BM.bload()["admins"]
    if "callback_query" in up:
        cq = up["callback_query"]
        if cq.get("from", {}).get("id") not in adm:
            return
        api("answerCallbackQuery", callback_query_id=cq["id"])
        msg = cq.get("message", {})
        if msg.get("chat", {}).get("type") != "private":
            return
        with LOCK:
            on_cb(msg["chat"]["id"], msg["message_id"], cq.get("data", ""))
    elif "message" in up:
        m = up["message"]
        if m.get("from", {}).get("id") not in adm or m.get("chat", {}).get("type") != "private" or "text" not in m:
            return
        with LOCK:
            on_text(m["chat"]["id"], m["text"])


def alerts():
    last = {}
    ram_t = 0
    exp_day = ""
    while True:
        time.sleep(60)
        try:
            d = BM.bload()
            if not d["alerts"] or not d["admins"]:
                continue
            for lab, unit in (("Xray", "xray"), ("Nginx", "nginx")):
                ok = T.active(unit)
                if lab in last and last[lab] != ok:
                    notify(("✅ " + lab + " est reparti") if ok else ("⚠️ " + lab + " est arrêté !"))
                last[lab] = ok
            used, tot = P.meminfo()
            if tot and used / tot >= 0.92 and time.time() - ram_t > 3600:
                ram_t = time.time()
                notify(f"⚠️ RAM élevée : {used}/{tot} Mo")
            today = P.today().isoformat()
            if exp_day != today and time.localtime().tm_hour >= 9:
                exp_day = today
                soon = [u for u in P.db_load()["users"] if u.get("expires") and not u.get("blocked")
                        and 0 <= (datetime.date.fromisoformat(u["expires"]) - P.today()).days <= 2]
                if soon:
                    notify("⌛ Comptes bientôt expirés :\n" + "\n".join(f"• {esc(u['name'])} ({u['proto']}) — {P.dl(u)}" for u in soon[:30]))
        except Exception:
            pass


def main():
    threading.Thread(target=alerts, daemon=True).start()
    off = 0
    hello = False
    while True:
        d = BM.bload()
        if not d["token"] or not d["admins"]:
            time.sleep(10)
            continue
        if not hello:
            hello = True
            notify("✅ Bot DÉSIRÉ DIGITAL démarré. Tape /menu")
        r = api("getUpdates", offset=off, timeout=25, allowed_updates=["message", "callback_query"])
        if not r.get("ok"):
            time.sleep(5)
            continue
        for up in r.get("result", []):
            off = up["update_id"] + 1
            try:
                handle(up)
            except Exception:
                pass


if __name__ == "__main__":
    main()
