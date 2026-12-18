#!/usr/bin/env bash
# Déménage l'affichage de MarketLab de vps-hub vers flotte-gnlf.
# À lancer en root SUR flotte-gnlf, une étape à la fois :
#
#   preparer   copie le site et démarre la pile ici ; le site public ne change pas
#   basculer   copie finale, puis vps-hub relaie vers ici (coupure : < 1 minute)
#   revenir    remet vps-hub en service, AVEC les comptes écrits entre-temps
#   etat       dit qui sert, sans rien modifier
#
# Le changement de DNS vient APRÈS `basculer`, quand tout est contrôlé.
set -euo pipefail

HUB=10.70.5.11
SITE=/opt/marketlab/public_html/marketlab
PILE=/opt/marketlab/pile
SRC=/opt/marketlab-src
REGLAGE=$SRC/data_local/cpanel.json
CADDY_HUB=/etc/caddy/sites/marketlab.caddy
ICI=$(cd "$(dirname "$0")" && pwd)

dire() { printf '%s\n' "$*"; }
mourir() { printf 'ARRÊT : %s\n' "$*" >&2; exit 1; }
# Toujours un script par l'entrée standard : rien à échapper.
hub() { ssh -o BatchMode=yes -o ConnectTimeout=15 -i /root/.ssh/flotte_boitiers "gnlf-admin@$HUB" 'sudo -n bash -s'; }

[[ $EUID -eq 0 ]] || mourir "à lancer en root"
[[ $(ip -4 -br addr show wg0 2>/dev/null) == *10.70.0.1/* ]] || mourir "ce n'est pas flotte-gnlf"

copier_du_hub() {   # copie exacte : ce qui a disparu là-bas disparaît ici
  install -d -m 755 /opt/marketlab/public_html
  rm -rf "$SITE.arrivee"; install -d -m 700 -o 1500 -g 1500 "$SITE.arrivee"
  echo "tar -C '$SITE' --exclude=./cache -cf - ." | hub | tar -C "$SITE.arrivee" --numeric-owner --same-owner -xpf -
  install -d -m 700 -o 1500 -g 1500 "$SITE.arrivee/cache"
  # Le propriétaire vient du hub : le compte du site y a un autre numéro
  # seulement si quelqu'un l'a changé ; ici c'est 1500, toujours.
  chown -R 1500:1500 "$SITE.arrivee"
  local la ici
  la=$(empreinte "$SITE" | hub); ici=$(empreinte "$SITE.arrivee" | bash)
  [[ -n $la && $la == "$ici" ]] || mourir "la copie diffère de l'original : rien n'est changé"
  dire "copie identique : $(find "$SITE.arrivee" -type f | wc -l) fichiers"
  # Le conteneur monte ce dossier : on change son CONTENU, pas le dossier.
  install -d -m 700 -o 1500 -g 1500 "$SITE"
  rsync -a --delete "$SITE.arrivee/" "$SITE/"
  rm -rf "$SITE.arrivee"
}

empreinte() {
  echo "cd '$1' && find . -path ./cache -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum"
}

reponse() { curl -s -o /dev/null -m 15 -w '%{http_code}' "$@" || true; }

local_repond() {    # 401 = le site est là, et il demande son mot de passe
  for _ in $(seq 20); do [[ $(reponse http://10.70.0.1:8200/) == 401 ]] && return 0; sleep 1; done
  return 1
}

regler() {          # regler local|ftps : où la fabrication dépose le site
  cp -p "$REGLAGE" "$REGLAGE.avant"
  python3 - "$REGLAGE" "$1" <<'P'
import json, os, sys
chemin, mode = sys.argv[1:]
d = json.load(open(chemin, encoding="utf-8"))
d.pop("racine_locale", None)
if mode == "local":
    d["racine_locale"] = "/opt/marketlab"
with open(chemin + ".neuf", "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
os.chmod(chemin + ".neuf", 0o600)
os.replace(chemin + ".neuf", chemin)
P
  rm -f "$REGLAGE.avant"
}

verrouiller() {     # ni publication ni veille pendant la bascule
  exec 9>"$SRC/.verrou_publication" 8>"$SRC/.verrou_veille"
  flock -w 600 9 || mourir "une publication est en cours depuis plus de 10 minutes"
  flock -w 600 8 || mourir "une veille est en cours depuis plus de 10 minutes"
}

caddy_hub() {       # caddy_hub <destination>
  hub <<H
set -e
[ -f $CADDY_HUB.avant-demenagement ] || cp -p $CADDY_HUB $CADDY_HUB.avant-demenagement
cp -p $CADDY_HUB /root/marketlab.caddy.precedent
sed -i -E 's#reverse_proxy [0-9.]+:8200#reverse_proxy $1:8200#' $CADDY_HUB
if caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 && grep -q 'reverse_proxy $1:8200' $CADDY_HUB; then
  systemctl reload caddy
else
  cp -p /root/marketlab.caddy.precedent $CADDY_HUB; echo "configuration web refusée" >&2; exit 1
fi
H
}

etat() {
  dire "vps-hub : $(echo "grep -oE 'reverse_proxy [0-9.]+:8200' $CADDY_HUB; docker ps -a --filter name=marketlab-web --format '{{.Status}}'" | hub | tr '\n' ' ')"
  dire "ici     : $(docker ps -a --filter name=marketlab-web --format '{{.Status}}')"
  dire "dépôt   : $(python3 -c "import json;print('local' if json.load(open('$REGLAGE')).get('racine_locale') else 'FTPS vers vps-hub')")"
  dire "public  : $(reponse https://marketlab.gnlfconsult.com/) (401 attendu)"
}

case ${1:-} in
preparer)
  python3 -c "import json,sys;sys.exit(bool(json.load(open('$REGLAGE')).get('racine_locale')))" || mourir "déjà basculé : preparer écraserait les comptes d'ici"
  install -d -m 755 "$PILE"
  install -m 644 "$ICI/compose.yml" "$ICI/apache-marketlab.conf" "$ICI/php-marketlab.ini" "$PILE/"
  copier_du_hub
  docker compose -f "$PILE/compose.yml" up -d
  local_repond || mourir "la pile d'ici ne répond pas comme prévu"
  dire "Prêt. Le site public est toujours servi par vps-hub."; etat ;;
basculer)
  grep -q racine_locale "$SRC/marketlab/ftps.py" || mourir "le code du dépôt local n'est pas encore sur ce serveur (git pull)"
  python3 -c "import json,sys;sys.exit(bool(json.load(open('$REGLAGE')).get('racine_locale')))" || mourir "déjà basculé"
  local_repond || mourir "lancer « preparer » d'abord"
  vu=$(echo "curl -s -o /dev/null -m 10 -w '%{http_code}' http://10.70.0.1:8200/" | hub || true)
  [[ $vu == 401 ]] || mourir "vps-hub ne joint pas la pile d'ici"
  verrouiller
  defaire() { dire "échec : retour à vps-hub"; regler ftps; caddy_hub 127.0.0.1 || true; echo "docker start marketlab-web-1 >/dev/null" | hub || true; }
  trap defaire EXIT
  # vps-hub arrêté AVANT la copie : aucun compte ne change pendant qu'on copie.
  echo "docker stop marketlab-web-1 >/dev/null" | hub
  copier_du_hub
  regler local
  caddy_hub 10.70.0.1
  sleep 2
  [[ $(reponse https://marketlab.gnlfconsult.com/) == 401 ]] || mourir "le site public ne répond pas"
  trap - EXIT
  dire "Basculé."; etat ;;
revenir)
  python3 -c "import json,sys;sys.exit(not json.load(open('$REGLAGE')).get('racine_locale'))" || mourir "pas basculé : rien à défaire"
  verrouiller
  docker compose -f "$PILE/compose.yml" stop
  # Les comptes et la navigation ont pu changer ici : on les ramène, en gardant
  # sur vps-hub une copie de ce qu'il avait.
  tar -C "$SITE" --exclude=./cache -cf - . | ssh -o BatchMode=yes -i /root/.ssh/flotte_boitiers "gnlf-admin@$HUB" \
    "sudo -n sh -c 'set -e; cp -a $SITE $SITE.avant-retour-\$(date +%Y%m%d%H%M); tar -C $SITE --same-owner --numeric-owner -xpf -; docker start marketlab-web-1 >/dev/null'"
  regler ftps
  caddy_hub 127.0.0.1
  sleep 2; etat ;;
etat) etat ;;
*) sed -n '2,12p' "$0"; exit 2 ;;
esac
