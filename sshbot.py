import sshmod as S
import protos as X


def creds(chat, u, BOT):
    P = BOT.P
    if u["proto"] != "ssh":
        BOT.send_links(chat, u)
        return
    t = f"👤 <b>{BOT.esc(u['name'])}</b> · {P.status(u)} · {P.dl(u)}\n"
    for k, v in S.host_info(P, u):
        t += f"\n<b>{BOT.esc(k)}</b>\n<code>{BOT.esc(v)}</code>"
    BOT.send(chat, t, [[BOT.B("« Menu", "m:m")]])


def cb(chat, mid, data, BOT):
    P, B, edit, send, esc, ST = BOT.P, BOT.B, BOT.edit, BOT.send, BOT.esc, BOT.ST
    a = data.split(":", 2)
    k = a[0]
    x = a[1] if len(a) > 1 else ""
    y = a[2] if len(a) > 2 else ""
    bk = [[B("« Retour", "ssh:m")]]
    mn = [[B("« Menu", "m:m")]]
    if k == "ssh":
        if x == "m":
            us = X.plist(P, "ssh")
            act = sum(1 for u in us if P.status(u) == "actif")
            on = sum(len(v) for v in S.sessions().values())
            kb = [[B("➕ Créer", "ssh:c"), B("📋 Lister", "ssh:l")],
                  [B("⏳ Prolonger", "ssh:p:e"), B("❌ Supprimer", "ssh:p:d")],
                  [B("🔒 Verrouiller / 🔓 Déverrouiller", "ssh:p:k")],
                  [B("🔑 Infos de connexion", "ssh:p:i")],
                  [B("« Retour", "m:m")]]
            edit(chat, mid, f"🔒 <b>SSH</b>\n👥 {len(us)} compte(s) · {act} actif(s) · 🟢 {on} connexion(s)", kb)
        elif x == "c":
            ST[chat] = {"step": "ssh_name"}
            send(chat, "✏️ Nom du compte SSH ? (3 à 16 : minuscules, chiffres, - _)\n/annuler pour arrêter")
        elif x == "l":
            rows = [f"• {esc(u['name'])} — {P.status(u)} — {P.dl(u)}" for u in X.plist(P, "ssh")[:40]]
            edit(chat, mid, "🔒 <b>Comptes SSH</b>\n" + ("\n".join(rows) or "Aucun compte"), bk)
        elif x == "p":
            us = X.plist(P, "ssh")
            if not us:
                edit(chat, mid, "🔒 Aucun compte SSH.", bk)
            else:
                lab = {"e": "Prolonger", "d": "Supprimer", "k": "Verrouiller / déverrouiller", "i": "Infos de connexion"}.get(y, "")
                rows = [[B(f"{u['name']} · {P.status(u)}", f"ssu:{y}:{u['name']}")] for u in us[:40]]
                edit(chat, mid, "🔒 " + lab + " : choisis un compte", rows + bk)
    elif k == "ssu":
        if x == "e":
            ST[chat] = {"step": "ssh_ext", "name": y}
            send(chat, f"⏳ Combien de jours ajouter à {esc(y)} ?\n/annuler pour arrêter")
        elif x == "d":
            edit(chat, mid, f"Supprimer <b>{esc(y)}</b> ?", [[B("✅ Oui, supprimer", "ssu:d2:" + y), B("Annuler", "ssh:m")]])
        elif x == "d2":
            ok, m = S.delete(P, y)
            edit(chat, mid, ("✅ " if ok else "❌ ") + esc(m), bk)
        elif x == "k":
            ok, m = S.toggle(P, y)
            edit(chat, mid, ("✅ " if ok else "❌ ") + esc(m), bk)
        elif x == "i":
            for u in X.plist(P, "ssh"):
                if u["name"] == y:
                    creds(chat, u, BOT)
    elif k == "t":
        if x == "m":
            kb = [[B("🔵 VLESS", "t:vless"), B("🟣 VMess", "t:vmess")],
                  [B("🟠 Trojan", "t:trojan"), B("🟢 Shadowsocks", "t:ss")],
                  [B("🔒 SSH", "t:ssh")], [B("« Menu", "m:m")]]
            edit(chat, mid, "🎁 <b>Compte test 24 h</b>\nChoisis le protocole :", kb)
        elif x in ("vless", "vmess", "trojan", "ss", "ssh"):
            edit(chat, mid, "⏳ Création du compte test...")
            ok, m, u = S.make_test(P, x)
            if ok:
                creds(chat, u, BOT)
            else:
                send(chat, "❌ " + esc(m), mn)


def text(chat, t, s, BOT):
    P, send, esc, ST, B = BOT.P, BOT.send, BOT.esc, BOT.ST, BOT.B
    back = [[B("« Menu", "m:m")]]
    st = s["step"]
    if st == "ssh_name":
        n = t.lower()
        if not S.NAME.fullmatch(n):
            send(chat, "Nom invalide (3 à 16 : minuscules, chiffres, - _). Réessaie ou /annuler")
        elif any(u["name"].lower() == n for u in P.db_load()["users"]):
            send(chat, "Ce nom existe déjà. Réessaie ou /annuler")
        else:
            s["name"] = n
            s["step"] = "ssh_days"
            send(chat, f"⏰ Durée en jours ? (0 = illimité, - = {P.load_cfg().get('default_days', 30)} par défaut)")
    elif st == "ssh_days":
        v = str(P.load_cfg().get("default_days", 30)) if t == "-" else t
        if not v.isdigit():
            send(chat, "Envoie un nombre de jours, ou /annuler")
            return
        ST.pop(chat, None)
        send(chat, "⏳ Création du compte, quelques secondes...")
        ok, m, u = S.create(P, s["name"], int(v))
        if ok:
            creds(chat, u, BOT)
        else:
            send(chat, "❌ " + esc(m), back)
    elif st == "ssh_ext":
        if not t.isdigit() or int(t) == 0:
            send(chat, "Envoie un nombre de jours (plus grand que 0), ou /annuler")
            return
        ST.pop(chat, None)
        ok, m = S.extend(P, s["name"], int(t))
        send(chat, ("✅ " if ok else "❌ ") + esc(m), back)


# ---------- v2 : carte et quota ----------
def creds(chat, u, BOT):
    P = BOT.P
    if u["proto"] != "ssh":
        BOT.send_links(chat, u)
        return
    BOT.send(chat, "<pre>" + BOT.esc("\n".join(S.card(P, u))) + "</pre>", [[BOT.B("« Menu", "m:m")]])


_old_text = text


def text(chat, t, s, BOT):
    P, send, esc, ST, B = BOT.P, BOT.send, BOT.esc, BOT.ST, BOT.B
    st = s["step"]
    if st == "ssh_days":
        v = str(P.load_cfg().get("default_days", 30)) if t == "-" else t
        if not v.isdigit():
            send(chat, "Envoie un nombre de jours, ou /annuler")
            return
        s["days"] = int(v)
        s["step"] = "ssh_quota"
        send(chat, f"⚡ Quota en Go ? (0 = illimité, - = {P.load_cfg().get('ssh_quota', 0)} par défaut)")
        return
    if st == "ssh_quota":
        v = str(P.load_cfg().get("ssh_quota", 0)) if t == "-" else t
        if not v.isdigit() or int(v) > 100000:
            send(chat, "Envoie un nombre de Go, ou /annuler")
            return
        ST.pop(chat, None)
        send(chat, "⏳ Création du compte, quelques secondes...")
        ok, m, u = S.create(P, s["name"], s["days"], quota=int(v))
        if ok:
            creds(chat, u, BOT)
        else:
            send(chat, "❌ " + esc(m), [[B("« Menu", "m:m")]])
        return
    _old_text(chat, t, s, BOT)

