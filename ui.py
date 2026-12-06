import os, re, select, shutil, sys, time, unicodedata

try:
    import termios
    import tty
except Exception:
    termios = None
    tty = None

BASE = "/opt/desire-panel"
ANSI = re.compile(r"\033\[[0-9;]*m")
EMO_CH = "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF]\ufe0f?"
EMO = re.compile(EMO_CH)
EMO_SP = re.compile("(?:" + EMO_CH + ") ?")
SRC = ["panel.py", "tools.py", "protos.py", "sshmod.py", "botmenu.py"]
CAL = {}
PM = None
_C = {"t": 0.0, "d": {}}


def cfg():
    if time.time() - _C["t"] > 1:
        try:
            _C["d"] = PM.load_cfg()
        except Exception:
            _C["d"] = {}
        _C["t"] = time.time()
    return _C["d"]


def uw(u):
    if u in CAL:
        return CAL[u]
    b = u[0]
    if unicodedata.combining(b) or b in "\ufe0f\u200d":
        return 0
    if "\ufe0f" in u:
        return 2
    return 2 if unicodedata.east_asian_width(b) in "WF" else 1


def tokens(s):
    out = []
    i = 0
    while i < len(s):
        m = ANSI.match(s, i)
        if m:
            out.append((m.group(), 0))
            i = m.end()
            continue
        j = i + 1
        while j < len(s) and (s[j] in "\ufe0f\u200d\u20e3" or unicodedata.combining(s[j])):
            j += 1
        u = s[i:j]
        out.append((u, uw(u)))
        i = j
    return out


def cw(ch):
    return uw(ch)


def vlen(s):
    return sum(w for _, w in tokens(s))


def clip(s, n):
    out = ""
    w = 0
    for u, wd in tokens(s):
        if wd and w + wd > n:
            break
        out += u
        w += wd
    return out + "\033[0m"


def strip(s):
    return EMO_SP.sub("", s) if s else s


def wrap(ln, inner):
    if vlen(ln) <= inner:
        return [ln]
    out = []
    cur = ""
    for wd in ln.split(" "):
        cand = wd if not cur else cur + " " + wd
        if cur and vlen(cand) > inner:
            out.append(cur)
            cur = "  " + wd
        else:
            cur = cand
    if cur:
        out.append(cur)
    return [clip(x, inner) for x in out]


def full(title, lines, w, tcolor, tag):
    BL, OR, X = PM.BL, PM.OR, PM.X
    inner = w - 4
    t = " " + clip(title, w - 6) + " "
    left = max(0, (w - 2 - vlen(t)) // 2)
    right = max(0, w - 2 - vlen(t) - left)
    out = [BL + "╔" + "═" * left + X + tcolor + t + X + BL + "═" * right + "╗" + X]
    for ln in lines:
        for seg in wrap(ln, inner):
            out.append(BL + "║" + X + " " + seg + " " * max(0, inner - vlen(seg)) + " " + BL + "║" + X)
    if tag:
        t2 = " " + clip(tag, w - 6) + " "
        l2 = max(0, (w - 2 - vlen(t2)) // 2)
        r2 = max(0, w - 2 - vlen(t2) - l2)
        out.append(BL + "╚" + "═" * l2 + X + OR + t2 + X + BL + "═" * r2 + "╝" + X)
    else:
        out.append(BL + "╚" + "═" * (w - 2) + "╝" + X)
    return out


def side(title, lines, w, tcolor, tag):
    BL, OR, X = PM.BL, PM.OR, PM.X
    t = " " + clip(title, w - 6) + " "
    out = [BL + "┏━" + X + tcolor + t + X + BL + "━" * max(0, w - 2 - vlen(t)) + X]
    for ln in lines:
        for seg in wrap(ln, w - 2):
            out.append(BL + "┃" + X + " " + seg)
    if tag:
        t2 = " " + clip(tag, w - 6) + " "
        out.append(BL + "┗━" + X + OR + t2 + X + BL + "━" * max(0, w - 2 - vlen(t2)) + X)
    else:
        out.append(BL + "┗" + "━" * (w - 1) + X)
    return out


def box(title, lines, w, tcolor, tag=None):
    c = cfg()
    if not c.get("ui_emoji", True):
        title = strip(title)
        lines = [strip(x) for x in lines]
        tag = strip(tag) if tag else tag
    if c.get("ui_style", "full") == "side":
        return side(title, lines, w, tcolor, tag)
    return full(title, lines, w, tcolor, tag)


def width(P=None):
    cols = shutil.get_terminal_size((46, 24)).columns
    v = cfg().get("ui_width", "auto")
    if isinstance(v, int) and v > 0:
        return max(26, min(v, cols - 1))
    return max(28, min(cols - 1, 64))


def collect_tokens():
    seen = []
    for f in SRC:
        try:
            txt = open(os.path.join(BASE, f), encoding="utf-8").read()
        except Exception:
            continue
        for m in EMO.finditer(txt):
            if m.group() not in seen:
                seen.append(m.group())
    return seen


def measure(toks):
    if termios is None or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    res = {}
    try:
        tty.setcbreak(fd)
        for t in toks:
            sys.stdout.write("\r\033[K" + t + "\033[6n")
            sys.stdout.flush()
            buf = ""
            end = time.time() + 0.4
            while time.time() < end and not buf.endswith("R"):
                r, _, _ = select.select([fd], [], [], 0.1)
                if r:
                    buf += os.read(fd, 32).decode("latin1")
            m = re.search(r"\[(\d+);(\d+)R", buf)
            if not m:
                return None
            res[t] = max(0, int(m.group(2)) - 1)
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()
    except Exception:
        return None
    finally:
        try:
            termios.tcflush(fd, termios.TCIFLUSH)
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        except Exception:
            pass
    return res


def calibrate():
    global CAL
    res = measure(collect_tokens())
    if res:
        CAL = res
        return True
    return False


def install(P):
    global PM
    PM = P
    P.cw = cw
    P.vlen = vlen
    P.clip = clip
    P.box = box
    P.ui_width = lambda: width(P)
    P.ui_calib = calibrate


def menu(w, P):
    import tools as T
    msg = ""
    while True:
        c = P.load_cfg()
        _C["t"] = 0.0
        cols = shutil.get_terminal_size((46, 24)).columns
        stl = "barre à gauche" if c.get("ui_style", "full") == "side" else "cadre complet"
        cal = "actif (" + str(len(CAL)) + " icônes)" if CAL else "inactif"
        lines = [f"🎨 Style : {P.GR}{stl}{P.X}",
                 f"📐 Largeur : {P.GR}{c.get('ui_width', 'auto')}{P.X} (écran : {cols} col.)",
                 f"😀 Emojis : {P.GR}{'oui' if c.get('ui_emoji', True) else 'non'}{P.X}",
                 f"🎯 Calibrage : {P.GR}{cal}{P.X}", "",
                 f"{P.NU}[01]{P.X} 🎨 Changer le style",
                 f"{P.NU}[02]{P.X} 📐 Choisir la largeur",
                 f"{P.NU}[03]{P.X} 😀 Emojis oui / non",
                 f"{P.NU}[04]{P.X} 🎯 Recalibrer les icônes",
                 f"{P.NU}[05]{P.X} 🔍 Aperçu du menu",
                 f"{P.NU}[00]{P.X} « Retour"]
        P.show(box("🎨 AFFICHAGE", lines, w, P.BL))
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
            ok = calibrate()
            msg = P.res(ok, ("Icônes calibrées (" + str(len(CAL)) + ")") if ok else "Ton terminal ne répond pas à la mesure : choisis le style barre à gauche")
        elif ch == "5":
            txt, _w = P.screen()
            P.show([txt])
            print()
            P.pause()
        else:
            msg = P.RD + "Choix invalide" + P.X
