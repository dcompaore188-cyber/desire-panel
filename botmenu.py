import getpass, json, os, re, time, urllib.request
import tools as T

BOT = "/opt/desire-panel/bot.json"
SVC = "desire-panel-bot"


def bload():
    try:
        d = json.load(open(BOT))
    except Exception:
        d = {}
    d.setdefault("token", "")
    d.setdefault("admins", [])
    d.setdefault("alerts", True)
    d.setdefault("username", "")
    return d


def bsave(d):
    fd = os.open(BOT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=2)
    os.chmod(BOT, 0o600)


def tg(token, method, payload=None):
    try:
        req = urllib.request.Request("https://api.telegram.org/bot" + token + "/" + method,
                                     data=json.dumps(payload or {}).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except Exception:
        return {"ok": False}


def run(w, P):
    msg = ""
    while True:
        d = bload()
        up = T.active(SVC)
        ids = ", ".join("…" + str(a)[-4:] for a in d["admins"])
        lines = [
            "🔑 Token : " + (P.GR + "enregistré" if d["token"] else P.RD + "absent") + P.X + (f" · @{d['username']}" if d["username"] else ""),
            "🆔 Admins : " + P.GR + str(len(d["admins"])) + P.X + (" (" + ids + ")" if ids else ""),
            "🔔 Alertes : " + (P.GR + "oui" if d["alerts"] else P.DM + "non") + P.X,
            "🤖 Bot : " + (P.GR + "● actif" if up else P.RD + "● arrêté") + P.X, "",
            f"{P.NU}[01]{P.X} 🔑 Saisir le token du bot",
            f"{P.NU}[02]{P.X} 🆔 Ajouter un ID Telegram",
            f"{P.NU}[03]{P.X} ➖ Retirer un ID",
            f"{P.NU}[04]{P.X} 🚀 Démarrer le bot",
            f"{P.NU}[05]{P.X} 🛑 Arrêter le bot",
            f"{P.NU}[06]{P.X} 🔔 Alertes oui / non",
            f"{P.NU}[07]{P.X} 🔍 Tester la connexion",
            f"{P.NU}[08]{P.X} 🧨 Supprimer le token",
            f"{P.NU}[00]{P.X} « Retour"]
        P.show(P.box("🤖 BOT TELEGRAM", lines, w, P.BL))
        if msg:
            print(msg)
            msg = ""
        c = P.ask("Choix > ").lstrip("0") or "0"
        if c == "0":
            return
        if c == "1":
            t = getpass.getpass("Token (saisie masquée, rien ne s'affiche) : ").strip()
            if not re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,50}", t):
                msg = P.RD + "Format de token invalide" + P.X
            else:
                r = tg(t, "getMe")
                if r.get("ok"):
                    d["token"] = t
                    d["username"] = r["result"].get("username", "")
                    bsave(d)
                    msg = P.res(True, "Token enregistré : @" + d["username"])
                else:
                    msg = P.res(False, "Token refusé ou Telegram injoignable")
        elif c == "2":
            v = P.ask("ID Telegram (chiffres) : ")
            if v.isdigit() and 5 <= len(v) <= 15:
                if int(v) not in d["admins"]:
                    d["admins"].append(int(v))
                    bsave(d)
                msg = P.res(True, "ID ajouté")
            else:
                msg = P.RD + "ID invalide" + P.X
        elif c == "3":
            if not d["admins"]:
                msg = P.DM + "Aucun ID enregistré" + P.X
            else:
                for i, a in enumerate(d["admins"], 1):
                    print(f"[{i}] …{str(a)[-4:]}")
                n = P.ask("Numéro à retirer : ")
                if n.isdigit() and 1 <= int(n) <= len(d["admins"]):
                    d["admins"].pop(int(n) - 1)
                    bsave(d)
                    msg = P.res(True, "ID retiré")
        elif c == "4":
            if not d["token"] or not d["admins"]:
                msg = P.RD + "Il faut un token et au moins un ID" + P.X
            else:
                T.sh(["systemctl", "enable", "--now", SVC + ".service"])
                time.sleep(3)
                ok = T.active(SVC)
                msg = P.res(ok, "Bot démarré" if ok else "Le bot ne démarre pas (journalctl -u " + SVC + ")")
        elif c == "5":
            T.sh(["systemctl", "disable", "--now", SVC + ".service"])
            msg = P.res(True, "Bot arrêté")
        elif c == "6":
            d["alerts"] = not d["alerts"]
            bsave(d)
            msg = P.res(True, "Alertes : " + ("oui" if d["alerts"] else "non"))
        elif c == "7":
            if not d["token"] or not d["admins"]:
                msg = P.RD + "Il faut un token et au moins un ID" + P.X
            else:
                ok = sum(1 for a in d["admins"] if tg(d["token"], "sendMessage", {"chat_id": a, "text": "✅ Test : le bot DÉSIRÉ DIGITAL est connecté."}).get("ok"))
                msg = P.res(ok > 0, f"Message de test reçu par {ok}/{len(d['admins'])} admin(s)" + ("" if ok else " (envoie d'abord /start à ton bot)"))
        elif c == "8":
            if P.ask("Supprimer le token et arrêter le bot ? (oui/non) : ").lower() in ("oui", "o"):
                T.sh(["systemctl", "disable", "--now", SVC + ".service"])
                d["token"] = ""
                d["username"] = ""
                bsave(d)
                msg = P.res(True, "Token supprimé")
        else:
            msg = P.RD + "Choix invalide" + P.X
