# Borne prix détournée → poste de scan inventaire

Réutilisation d'une borne prix (carte d'extension Gemasy/Gemsphy `EXTN-10_Z_V2.0.4`, ordinateur
**ODROID-C4**) comme poste fixe de scan pour l'application inventaire.

La borne affiche **l'application complète** en plein écran (`/dashboard`), utilisable au doigt grâce
à l'écran tactile. Le lecteur de codes-barres « tape » le code comme un clavier : depuis n'importe
quelle page, un scan ouvre la fiche de l'article (capture globale de `Layout.jsx` → `/scan-qrcode`).
Aucune modification de code n'est nécessaire. Pour un poste limité au scan, utiliser plutôt
`URL=…/tc57/scan`.

## Matériel de la borne

| Élément | Rôle | Vu par Linux comme |
|---|---|---|
| ODROID-C4 (rouge, eMMC 16 Go) | Ordinateur | — |
| Carte LCD JRY-W9 (HDMI/VGA → LVDS) | Pilote la dalle | Écran HDMI |
| Carte jaune | Rétroéclairage LED | — |
| Petite carte bleue | Contrôleur tactile | `wch Touch` (QinHeng 1a86:e2e4), reconnu d'office |
| Moteur derrière la fenêtre ronde | Lecteur **Datalogic** (USB-COM) | **Port série `/dev/ttyACM0`** (constaté) |
| Haut-parleurs | Audio | Carte son USB C-Media |
| Carte verte Gemasy | Alimentation 12 V / PoE, RJ45, USB, ampli audio | — |

## 1. Installer le système

On remplace tout : le logiciel d'origine n'est pas conservé.

1. Télécharger **Armbian pour ODROID-C4** (version *Bookworm minimal / CLI*) :
   <https://www.armbian.com/odroid-c4/>
2. L'écrire avec **balenaEtcher** :
   - **sur une carte micro-SD** (le plus simple) : l'ODROID-C4 démarre sur la SD si elle est insérée ;
   - **ou directement sur l'eMMC** : sortir le module orange « 16 », le brancher sur un adaptateur
     eMMC → USB (environ 5 €) et l'écrire comme une clé USB.
3. Brancher un clavier USB et le câble réseau (RJ45 de la carte Gemasy), puis démarrer.
   Au premier démarrage, Armbian demande le mot de passe root et la création d'un utilisateur.
4. Noter l'adresse IP (`ip a`) et continuer en SSH.

> Si l'écran reste noir : la carte LCD n'aime pas toujours la résolution envoyée. Dans
> `/boot/armbianEnv.txt`, ajouter `extraargs=video=HDMI-A-1:1920x1080@60` (ou la résolution
> de la dalle), puis redémarrer.

## 2. Identifier le lecteur de codes-barres

```bash
sudo apt install -y usbutils evtest
lsusb                      # le lecteur doit apparaître (Honeywell, Zebra, Newland, Datalogic…)
ls /dev/input/by-id/       # présent ici = mode clavier ✅
ls /dev/ttyACM* /dev/ttyUSB* 2>/dev/null   # présent ici = mode série ⚠️
sudo evtest                # choisir le lecteur, scanner un code : les touches doivent défiler
```

- **Mode clavier (HID)** : parfait, passer à l'étape 3.
- **Mode série** (c'est le cas sur cette borne : `/dev/ttyACM0`) : le script installe
  [`scanner-bridge.py`](scanner-bridge.py), un petit service (`borne-scanner`) qui lit les codes
  sur le port série et les retape sur un clavier virtuel, suivis d'Entrée. Pour vérifier :
  `SCANNER_DEBUG=1 python3 /usr/local/bin/borne-scanner-bridge` puis scanner un code.
  Autre solution : reprogrammer le lecteur en « USB HID Keyboard » en scannant le
  code-barres de configuration du fabricant (chercher le modèle relevé avec `lsusb` + « USB HID
  barcode »). Autre solution : un petit service qui lit le port série et injecte les touches.
- **N'apparaît pas du tout** : le lecteur passe peut-être par le microcontrôleur de la carte
  Gemasy. Le débrancher de celle-ci et le relier directement à un port USB de l'ODROID avec un
  câble adapté au modèle.

### Disposition du clavier

La borne est en **AZERTY** (`KB_LAYOUT=fr`, par défaut) pour le clavier physique et la saisie au
doigt. Le pont `scanner-bridge.py` tape les codes selon la même disposition (`SCANNER_LAYOUT`, réglé
par le script). Les deux doivent rester identiques, sinon un code `3017620422003` sort en
`"à&è...`. Pour une borne en QWERTY : `KB_LAYOUT=us`.

## 3. Mode kiosque

Copier [`setup-kiosk.sh`](setup-kiosk.sh) sur la borne et le lancer :

```bash
scp setup-kiosk.sh scanner-bridge.py root@192.168.1.143:/root/
ssh root@192.168.1.143
URL=https://inventaire.laboguin.com/dashboard ROTATION=90 bash setup-kiosk.sh
reboot
```

| Variable | Défaut | Usage |
|---|---|---|
| `URL` | `https://inventaire.laboguin.com/dashboard` | Ou `http://192.168.1.37:8080/dashboard` en local ; `/tc57/scan` pour un poste scan seul |
| `ROTATION` | `normal` | `90` ou `270` si la dalle est montée en portrait |
| `KB_LAYOUT` | `fr` | Disposition du kiosque et du pont lecteur (`us` pour QWERTY) |
| `KIOSK_USER` | `borne` | Compte Linux sans droits qui lance le navigateur |

Le script installe **cage** (un compositeur Wayland qui n'affiche qu'une seule application) et
**Chromium** en mode `--kiosk`. Il crée un service systemd qui démarre au boot et relance le
navigateur s'il plante.

## 4. Compte de l'appli pour la borne

Créer dans **Utilisateurs** un compte dédié, par exemple `borne-atelier`, avec le rôle
**Technicien** (lecture des articles + création de mouvements, rien d'autre). Au premier démarrage,
se connecter une fois sur la borne avec ce compte : le jeton est gardé dans le profil Chromium.

⚠️ Le jeton JWT expire au bout de **24 h** (`ACCESS_TOKEN_EXPIRE_MINUTES` dans
`backend/app/auth.py`). Sans changement côté appli, il faudra se reconnecter chaque jour sur la borne.

## Dépannage

```bash
systemctl status borne-kiosk        # état du kiosque
journalctl -u borne-kiosk -f        # journaux
journalctl -u borne-scanner -f      # codes reçus par le pont série
systemctl stop borne-kiosk          # récupérer la console (Ctrl+Alt+F2 pour un autre tty)
```

- **Le tactile répond à l'envers après rotation** : le script écrit
  `/etc/udev/rules.d/99-borne-tactile.rules` selon `ROTATION`. Valeur validée sur la borne en
  `ROTATION=90` : `0 -1 1 1 0 0`. Si le tactile est inversé, essayer `0 1 0 -1 0 1`, puis
  `udevadm control --reload && udevadm trigger && systemctl restart borne-kiosk`.
- **Le lecteur ne s'allume pas** : ModemManager a sondé le port série au démarrage. Le script le
  désactive et ajoute une règle udev `ID_MM_DEVICE_IGNORE` pour les lecteurs Datalogic (`05f9`).
- **Pas de son** : la sortie audio passe par la carte Gemasy. Le bip de scan vient souvent du
  lecteur lui-même, donc ce n'est pas bloquant.
- **Alimentation** : la carte Gemasy accepte le jack DC (alimentation d'origine) et probablement le
  PoE sur le RJ45. Garder l'alimentation d'origine.
