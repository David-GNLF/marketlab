"""Publier vers un dossier de CETTE machine, sans FTPS.

Quand le site est servi par le serveur qui le fabrique, passer par le réseau
n'apporte que des pannes. `SessionLocale` offre les opérations FTP dont le
projet se sert (et elles seules), sur un dossier : le reste du code ne voit
aucune différence.

S'active par une seule ligne dans `data_local/cpanel.json` :

    "racine_locale": "/opt/marketlab"

`dossier_distant` garde sa valeur et se lit sous cette racine. Retirer la ligne
fait revenir au FTPS.
"""

import ftplib
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


class SessionLocale:
    def __init__(self, racine: str | Path, dossier_site: str):
        self._racine = Path(racine).resolve()
        site = self._vrai(dossier_site)
        # Le dossier du site n'est JAMAIS créé ici. Absent, c'est une erreur de
        # réglage ou un déménagement inachevé : publier dans le vide ferait
        # aussi recréer les comptes des robots à leur capital de départ.
        if not site.is_dir():
            raise FileNotFoundError(f"dossier du site absent : {site}")
        infos = site.stat()
        # Le serveur web écrit aussi (comptes, sessions, cache) : chaque
        # fichier posé doit appartenir au même utilisateur que le site.
        self._uid, self._gid = infos.st_uid, infos.st_gid

    def _vrai(self, chemin: str) -> Path:
        cible = (self._racine / str(chemin).lstrip("/")).resolve()
        if cible != self._racine and self._racine not in cible.parents:
            raise ftplib.error_perm(f"550 hors du dossier du site : {chemin}")
        return cible

    def _donner(self, chemin, mode: int) -> None:
        os.chmod(chemin, mode)
        if hasattr(os, "chown") and os.geteuid() == 0:
            os.chown(chemin, self._uid, self._gid)

    def getwelcome(self) -> str:
        return f"dépôt local : {self._racine}"

    def cwd(self, chemin: str) -> None:
        if not self._vrai(chemin).is_dir():
            raise ftplib.error_perm(f"550 dossier absent : {chemin}")
        self._courant = chemin

    def nlst(self) -> list[str]:
        return sorted(p.name for p in self._vrai(self._courant).iterdir())

    def mkd(self, chemin: str) -> None:
        cible = self._vrai(chemin)
        try:
            cible.mkdir()
        except OSError as exc:
            raise ftplib.error_perm(f"550 {exc}") from exc
        self._donner(cible, 0o700)

    def mlsd(self, chemin: str = ""):
        dossier = self._vrai(chemin)
        if not dossier.is_dir():
            raise ftplib.error_perm(f"550 dossier absent : {chemin}")
        for p in sorted(dossier.iterdir()):
            infos = p.stat()
            modifie = datetime.fromtimestamp(infos.st_mtime, timezone.utc)
            yield p.name, {"type": "dir" if p.is_dir() else "file",
                           "size": str(infos.st_size),
                           "modify": modifie.strftime("%Y%m%d%H%M%S")}

    def retrbinary(self, commande: str, rappel) -> None:
        cible = self._vrai(self._argument(commande, "RETR"))
        try:
            rappel(cible.read_bytes())
        except OSError as exc:
            raise ftplib.error_perm(f"550 {exc}") from exc

    def storbinary(self, commande: str, flux) -> None:
        """Écrit à côté, puis remplace d'un coup : un visiteur ne lit jamais
        un fichier à moitié écrit, et un disque plein n'abîme pas l'ancien."""
        cible = self._vrai(self._argument(commande, "STOR"))
        provisoire = None
        try:
            fd, provisoire = tempfile.mkstemp(prefix=".depot-", dir=cible.parent)
            with os.fdopen(fd, "wb") as sortie:
                while bloc := flux.read(1 << 16):
                    sortie.write(bloc)
            self._donner(provisoire, 0o600)
            os.replace(provisoire, cible)
        except OSError as exc:
            if provisoire:
                Path(provisoire).unlink(missing_ok=True)
            raise ftplib.error_perm(f"550 {exc}") from exc

    def delete(self, chemin: str) -> None:
        try:
            self._vrai(chemin).unlink()
        except OSError as exc:
            raise ftplib.error_perm(f"550 {exc}") from exc

    @staticmethod
    def _argument(commande: str, verbe: str) -> str:
        lu, _, chemin = commande.partition(" ")
        if lu.upper() != verbe or not chemin:
            raise ftplib.error_perm(f"500 commande inattendue : {commande}")
        return chemin

    def quit(self) -> None:
        pass

    close = quit
