#!/usr/bin/env python3
"""
Pont lecteur de codes-barres série → clavier virtuel.

Le lecteur de la borne prix se présente en port série USB (/dev/ttyACM0) et non en
clavier. Ce service lit chaque code reçu et le « tape » via un clavier virtuel (uinput),
suivi d'Entrée, exactement comme le ferait une douchette USB HID. La page /tc57/scan
de l'application (hook useBarcodeScanner) le reçoit donc sans aucune modification.

Les touches sont envoyées selon la disposition du kiosque (SCANNER_LAYOUT, « fr » par
défaut) : elle doit être identique à XKB_DEFAULT_LAYOUT du service borne-kiosk.

Variables d'environnement :
  SCANNER_DEV    périphérique série (défaut : premier /dev/serial/by-id/*, sinon /dev/ttyACM0)
  SCANNER_LAYOUT « fr » (AZERTY, défaut) ou « us » (QWERTY)
  SCANNER_DEBUG  1 pour afficher les codes lus dans le journal
"""
import glob
import os
import select
import sys
import termios
import time

from evdev import UInput, ecodes as e

DEBUG = os.environ.get("SCANNER_DEBUG") == "1"

LAYOUT = os.environ.get("SCANNER_LAYOUT", "fr").lower()
MAJ, ALTGR = "maj", "altgr"


def _table_us():
    t = {}
    for c in "abcdefghijklmnopqrstuvwxyz":
        t[c] = ("KEY_" + c.upper(), ())
        t[c.upper()] = ("KEY_" + c.upper(), (MAJ,))
    for c in "1234567890":
        t[c] = ("KEY_" + c, ())
    for c, (cle, maj) in {
        " ": ("SPACE", 0), "-": ("MINUS", 0), "_": ("MINUS", 1), "=": ("EQUAL", 0),
        "+": ("EQUAL", 1), ".": ("DOT", 0), ",": ("COMMA", 0), "/": ("SLASH", 0),
        "?": ("SLASH", 1), ";": ("SEMICOLON", 0), ":": ("SEMICOLON", 1),
        "'": ("APOSTROPHE", 0), '"': ("APOSTROPHE", 1), "[": ("LEFTBRACE", 0),
        "]": ("RIGHTBRACE", 0), "{": ("LEFTBRACE", 1), "}": ("RIGHTBRACE", 1),
        "\\": ("BACKSLASH", 0), "|": ("BACKSLASH", 1), "!": ("1", 1), "@": ("2", 1),
        "#": ("3", 1), "$": ("4", 1), "%": ("5", 1), "^": ("6", 1), "&": ("7", 1),
        "*": ("8", 1), "(": ("9", 1), ")": ("0", 1), "<": ("COMMA", 1),
        ">": ("DOT", 1), "`": ("GRAVE", 0), "~": ("GRAVE", 1),
    }.items():
        t[c] = ("KEY_" + cle, (MAJ,) if maj else ())
    return t


def _table_fr():
    # AZERTY : A/Q, Z/W et M déplacés ; les chiffres demandent Maj
    place = {"a": "Q", "q": "A", "z": "W", "w": "Z", "m": "SEMICOLON"}
    t = {}
    for c in "abcdefghijklmnopqrstuvwxyz":
        cle = "KEY_" + place.get(c, c.upper())
        t[c] = (cle, ())
        t[c.upper()] = (cle, (MAJ,))
    for c in "1234567890":
        t[c] = ("KEY_" + c, (MAJ,))
    for c, (cle, mods) in {
        " ": ("SPACE", ()), "&": ("1", ()), '"': ("3", ()), "'": ("4", ()),
        "(": ("5", ()), "-": ("6", ()), "_": ("8", ()), ")": ("MINUS", ()),
        "=": ("EQUAL", ()), "+": ("EQUAL", (MAJ,)), ",": ("M", ()), "?": ("M", (MAJ,)),
        ";": ("COMMA", ()), ".": ("COMMA", (MAJ,)), ":": ("DOT", ()), "/": ("DOT", (MAJ,)),
        "!": ("SLASH", ()), "*": ("BACKSLASH", ()), "$": ("RIGHTBRACE", ()),
        "<": ("102ND", ()), ">": ("102ND", (MAJ,)), "%": ("APOSTROPHE", (MAJ,)),
        "@": ("0", (ALTGR,)), "#": ("3", (ALTGR,)), "{": ("4", (ALTGR,)),
        "[": ("5", (ALTGR,)), "|": ("6", (ALTGR,)), "\\": ("8", (ALTGR,)),
        "]": ("MINUS", (ALTGR,)), "}": ("EQUAL", (ALTGR,)), "~": ("2", (ALTGR,)),
    }.items():
        t[c] = ("KEY_" + cle, mods)
    return t


TOUCHES = {c: (getattr(e, cle), mods)
           for c, (cle, mods) in (_table_us() if LAYOUT == "us" else _table_fr()).items()}
MODIFICATEURS = {MAJ: e.KEY_LEFTSHIFT, ALTGR: e.KEY_RIGHTALT}

CAPACITES = {e.EV_KEY: sorted({k for k, _ in TOUCHES.values()}
                              | set(MODIFICATEURS.values()) | {e.KEY_ENTER})}


def trouver_peripherique():
    if os.environ.get("SCANNER_DEV"):
        return os.environ["SCANNER_DEV"]
    par_id = sorted(glob.glob("/dev/serial/by-id/*"))
    return par_id[0] if par_id else "/dev/ttyACM0"


def ouvrir_serie(chemin):
    fd = os.open(chemin, os.O_RDONLY | os.O_NOCTTY)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0                     # iflag : brut
    attrs[1] = 0                     # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0                     # lflag : pas d'écho, pas de mode ligne
    attrs[4] = attrs[5] = termios.B9600   # ignoré en USB CDC, utile si vrai UART
    attrs[6][termios.VMIN] = 1
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIFLUSH)
    return fd


def taper(ui, code):
    for c in code:
        if c not in TOUCHES:
            continue
        touche, mods = TOUCHES[c]
        for m in mods:
            ui.write(e.EV_KEY, MODIFICATEURS[m], 1)
        ui.write(e.EV_KEY, touche, 1)
        ui.write(e.EV_KEY, touche, 0)
        for m in mods:
            ui.write(e.EV_KEY, MODIFICATEURS[m], 0)
        ui.syn()
        time.sleep(0.004)            # < 50 ms entre caractères : reconnu comme un scan
    ui.write(e.EV_KEY, e.KEY_ENTER, 1)
    ui.write(e.EV_KEY, e.KEY_ENTER, 0)
    ui.syn()


def main():
    ui = UInput(CAPACITES, name="borne-scanner-virtuel")
    time.sleep(1)                    # laisser le compositeur détecter le clavier virtuel
    while True:
        chemin = trouver_peripherique()
        try:
            fd = ouvrir_serie(chemin)
        except OSError as err:
            print(f"Lecteur indisponible ({chemin}) : {err} — nouvel essai dans 3 s", flush=True)
            time.sleep(3)
            continue
        print(f"Lecteur ouvert : {chemin}", flush=True)
        tampon = b""
        try:
            while True:
                pret, _, _ = select.select([fd], [], [], 0.15)
                if not pret:
                    # Pas de terminateur configuré sur le lecteur : on valide après 150 ms de silence
                    code = tampon.decode("ascii", "ignore").strip()
                    tampon = b""
                    if code:
                        if DEBUG:
                            print(f"Code lu : {code}", flush=True)
                        taper(ui, code)
                    continue
                lu = os.read(fd, 256)
                if not lu:
                    raise OSError("fin de flux")
                tampon += lu
                # Fin de code : CR, LF ou TAB selon la configuration du lecteur
                while any(s in tampon for s in (b"\r", b"\n", b"\t")):
                    pos = min(tampon.find(s) for s in (b"\r", b"\n", b"\t") if s in tampon)
                    brut, tampon = tampon[:pos], tampon[pos + 1:]
                    code = brut.decode("ascii", "ignore").strip()
                    if code:
                        if DEBUG:
                            print(f"Code lu : {code}", flush=True)
                        taper(ui, code)
        except OSError as err:
            print(f"Lecteur déconnecté : {err}", flush=True)
            os.close(fd)
            time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
