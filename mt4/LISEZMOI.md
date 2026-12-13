# Automate MetaTrader 4 — Swing H4 MarketLab

`SwingH4_MarketLab.mq4` applique dans MT4 la même règle que le scanner
MarketLab (tendance EMA 50/200 H4, repli du RSI 40/60, première clôture H4
au-delà de l'EMA 50 ; stop 2 ATR, objectif 2 R, sortie à 10 jours).

## Installation (une fois)

1. Dans MT4 : **Fichier → Ouvrir le dossier des données**.
2. Copier `SwingH4_MarketLab.mq4` dans `MQL4\Experts`.
3. Dans MT4, panneau **Navigateur** → clic droit sur **Experts** → **Actualiser**.
4. Double-cliquer sur l'automate pour l'ouvrir dans **MetaEditor**, puis
   **Compiler** (F7). Il doit afficher « 0 errors ». En cas d'erreur, copier
   le message de l'onglet « Erreurs ».

## Mise en route

1. Ouvrir un graphique par paire : EURUSD#, USDJPY#, GBPUSD#, USDCHF#
   (l'unité du graphique n'importe pas).
2. Glisser l'automate sur chaque graphique. Dans l'onglet **Commun**, cocher
   **« Autoriser le trading en direct »**. Dans **Paramètres** :
   - `RisquePct = 1.0` (10 $ sur un compte de 1 000 $) ;
   - `ConfirmationH1 = false` (règle d'origine) ou `true` (variante H1) ;
   - `MaxPositionsTotal = 2` (les 4 paires sont toutes en dollar : au-delà
     de 2 positions, c'est le même pari empilé) ;
   - `AutoriserCompteReel = false` — l'automate refuse alors de démarrer sur
     un compte réel.
3. Activer le bouton **AutoTrading** de la barre d'outils (vert).
4. Un smiley 🙂 en haut à droite de chaque graphique = automate actif.

## Ce qu'il faut savoir

- **MT4 doit rester ouvert** et l'ordinateur allumé : si MT4 est fermé,
  l'automate ne voit rien et ne gère pas la sortie à 10 jours (les stops et
  objectifs, eux, sont chez XM et restent actifs).
- Le journal de l'automate est dans l'onglet **Experts** du Terminal
  (signaux vus, positions ouvertes, signaux ignorés et pourquoi).
- Les bougies H4 de XM sont alignées sur l'heure du serveur XM, celles de
  MarketLab sur l'UTC : l'automate et le scanner peuvent voir des signaux
  décalés de quelques heures. Ce n'est pas une panne.
- L'automate passe des ordres sur le compte où il est activé. C'est son
  titulaire qui l'installe, l'active et peut l'arrêter à tout moment
  (bouton AutoTrading).
