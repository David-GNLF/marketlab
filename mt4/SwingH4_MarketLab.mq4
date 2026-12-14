//+------------------------------------------------------------------+
//| SwingH4_MarketLab.mq4                                            |
//| Automate de la stratégie « Swing H4 » de MarketLab (GNLF)        |
//|                                                                  |
//| RÈGLE (identique au scanner MarketLab et au rejeu du 13/12/2026) |
//|  ACHAT : EMA 50 > EMA 200 (H4) ; le RSI 14 H4 repasse au-dessus  |
//|          de 40 ; puis la PREMIÈRE bougie H4 qui clôture au-dessus|
//|          de l'EMA 50 dans les 12 bougies suivantes = entrée.     |
//|  VENTE : miroir (EMA 50 < EMA 200 ; RSI repasse sous 60 ;        |
//|          clôture sous l'EMA 50).                                 |
//|  Stop = 2 x ATR 14 H4 ; objectif = 2 fois la distance du stop ;  |
//|  sortie au bout de 10 jours si ni l'un ni l'autre.               |
//|  Option : confirmation H1 (clôture H1 du bon côté de l'EMA 20 H1 |
//|  avec RSI 14 H1 du bon côté de 50, dans les 4 h suivantes).      |
//|                                                                  |
//| GARDE-FOUS                                                       |
//|  - refuse de démarrer sur un compte RÉEL sauf si                 |
//|    AutoriserCompteReel = true (choix explicite du titulaire) ;   |
//|  - taille par le RISQUE : RisquePct du solde perdu au stop ;     |
//|    moitié si le trade reprend le même pari qu'une position       |
//|    ouverte (même devise exposée dans le même sens) ;             |
//|  - une position par instrument, MaxPositionsTotal au total ;     |
//|  - trade écarté si le lot minimum risquerait plus de 1,5 fois    |
//|    le risque voulu.                                              |
//|                                                                  |
//| UTILISATION : attacher l'automate à UN graphique par paire       |
//| (EURUSD#, USDJPY#, GBPUSD#, USDCHF#). L'unité du graphique       |
//| n'importe pas : l'automate lit lui-même H4 et H1.                |
//+------------------------------------------------------------------+
#property copyright "MarketLab — GNLF Consult"
#property version   "1.01"
#property strict

input double RisquePct           = 1.0;      // % du solde risqué par trade
input bool   ConfirmationH1      = false;    // attendre la confirmation H1
input int    MaxPositionsTotal   = 2;        // positions de l'automate, tous graphiques
input int    DureeMaxJours       = 10;       // sortie forcée au-delà
input double SeuilAchatRSI       = 40.0;     // RSI qui repasse au-dessus = repli fini
input double SeuilVenteRSI       = 60.0;     // RSI qui repasse au-dessous = rebond fini
input int    FenetreConfirmation = 12;       // bougies H4 après le croisement du RSI
input int    GlissementPoints    = 20;       // écart de prix toléré à l'exécution
input bool   AutoriserCompteReel = false;    // DOIT rester false en démo
input int    Magic               = 20261213; // identifiant des ordres de l'automate

datetime g_derniereH4      = 0;
datetime g_derniereH1      = 0;
int      g_attenteSens     = 0;   // +1 achat, -1 vente, 0 rien
double   g_attenteDistance = 0;
datetime g_attenteDebut    = 0;
datetime g_attenteFin      = 0;

//+------------------------------------------------------------------+
int OnInit()
  {
   if(!IsDemo() && !AutoriserCompteReel)
     {
      Alert("SwingH4 MarketLab : compte RÉEL détecté. L'automate ne démarre pas "
            "(réglage AutoriserCompteReel = false).");
      return(INIT_FAILED);
     }
   g_derniereH4 = iTime(NULL, PERIOD_H4, 0);   // on n'agit pas sur une bougie déjà entamée
   g_derniereH1 = iTime(NULL, PERIOD_H1, 0);
   Print("SwingH4 MarketLab démarré sur ", Symbol(), " — risque ", DoubleToString(RisquePct, 2),
         " %, confirmation H1 : ", (ConfirmationH1 ? "oui" : "non"));
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   GererDuree();

   datetime tH4 = iTime(NULL, PERIOD_H4, 0);
   if(tH4 != g_derniereH4 && tH4 > 0)
     {
      g_derniereH4 = tH4;
      int sens = SignalH4();
      // pouls : une ligne par bougie H4 examinée, signal ou non — sans elle,
      // une nuit sans signal ne se distingue pas d'un automate arrêté
      Print("Bougie H4 close examinée sur ", Symbol(), " : ",
            (sens == 0 ? "pas de signal" : (sens == 1 ? "signal ACHAT" : "signal VENTE")),
            " (RSI ", DoubleToString(iRSI(NULL, PERIOD_H4, 14, PRICE_CLOSE, 1), 1), ")");
      if(sens != 0)
        {
         double distance = 2.0 * iATR(NULL, PERIOD_H4, 14, 1);
         Print("Signal Swing H4 ", (sens == 1 ? "ACHAT" : "VENTE"), " sur ", Symbol(),
               " — distance du stop ", DoubleToString(distance, Digits));
         if(!ConfirmationH1)
            Entrer(sens, distance);
         else
           {
            g_attenteSens     = sens;
            g_attenteDistance = distance;
            g_attenteDebut    = tH4;                 // clôture de la bougie du signal
            g_attenteFin      = tH4 + 4 * 3600;
           }
        }
     }

   if(ConfirmationH1 && g_attenteSens != 0)
     {
      datetime tH1 = iTime(NULL, PERIOD_H1, 0);
      if(tH1 != g_derniereH1 && tH1 > 0)
        {
         g_derniereH1 = tH1;
         datetime ouverture = iTime(NULL, PERIOD_H1, 1);   // dernière H1 close
         if(ouverture >= g_attenteDebut && ConfirmeH1(g_attenteSens))
           {
            Print("Confirmation H1 obtenue sur ", Symbol());
            Entrer(g_attenteSens, g_attenteDistance);
            g_attenteSens = 0;
           }
        }
      if(g_attenteSens != 0 && TimeCurrent() >= g_attenteFin)
        {
         Print("Pas de confirmation H1 en 4 h sur ", Symbol(), " : signal abandonné");
         g_attenteSens = 0;
        }
     }
  }

//+------------------------------------------------------------------+
//| Condition de confirmation sur la bougie H4 de rang k             |
//+------------------------------------------------------------------+
bool ConfirmeH4(int sens, int k)
  {
   double c    = iClose(NULL, PERIOD_H4, k);
   double e50  = iMA(NULL, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE, k);
   double e200 = iMA(NULL, PERIOD_H4, 200, 0, MODE_EMA, PRICE_CLOSE, k);
   if(sens == 1)
      return(c > e50 && e50 > e200);
   return(c < e50 && e50 < e200);
  }

//+------------------------------------------------------------------+
//| Signal porté par la dernière bougie H4 close (rang 1), ou 0      |
//+------------------------------------------------------------------+
int SignalH4()
  {
   if(iBars(NULL, PERIOD_H4) < 220)
      return(0);                                   // historique H4 insuffisant
   int sens = 0;
   if(ConfirmeH4(1, 1))
      sens = 1;
   else
      if(ConfirmeH4(-1, 1))
         sens = -1;
   if(sens == 0)
      return(0);

   // le croisement du RSI le plus récent dans la fenêtre
   for(int k = 1; k <= FenetreConfirmation + 1; k++)
     {
      double r0   = iRSI(NULL, PERIOD_H4, 14, PRICE_CLOSE, k + 1);
      double r1   = iRSI(NULL, PERIOD_H4, 14, PRICE_CLOSE, k);
      double e50  = iMA(NULL, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE, k);
      double e200 = iMA(NULL, PERIOD_H4, 200, 0, MODE_EMA, PRICE_CLOSE, k);
      bool croise = false;
      if(sens == 1)
         croise = (r0 < SeuilAchatRSI && r1 >= SeuilAchatRSI && e50 > e200);
      else
         croise = (r0 > SeuilVenteRSI && r1 <= SeuilVenteRSI && e50 < e200);
      if(!croise)
         continue;
      // la bougie 1 doit être la PREMIÈRE à confirmer depuis le croisement
      for(int j = k; j >= 2; j--)
         if(ConfirmeH4(sens, j))
            return(0);                             // signal déjà passé
      return(sens);
     }
   return(0);
  }

//+------------------------------------------------------------------+
bool ConfirmeH1(int sens)
  {
   double c    = iClose(NULL, PERIOD_H1, 1);
   double e20  = iMA(NULL, PERIOD_H1, 20, 0, MODE_EMA, PRICE_CLOSE, 1);
   double rsi  = iRSI(NULL, PERIOD_H1, 14, PRICE_CLOSE, 1);
   if(sens == 1)
      return(c > e20 && rsi > 50.0);
   return(c < e20 && rsi < 50.0);
  }

//+------------------------------------------------------------------+
//| Exposition d'une devise par une position : +1, -1 ou 0           |
//+------------------------------------------------------------------+
int Exposition(string symbole, int type, string devise)
  {
   int s = (type == OP_BUY ? 1 : -1);
   if(StringSubstr(symbole, 0, 3) == devise)
      return(s);
   if(StringSubstr(symbole, 3, 3) == devise)
      return(-s);
   return(0);
  }

bool MemePari(int sens)
  {
   int type = (sens == 1 ? OP_BUY : OP_SELL);
   string devises[2];
   devises[0] = StringSubstr(Symbol(), 0, 3);
   devises[1] = StringSubstr(Symbol(), 3, 3);
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderMagicNumber() != Magic || OrderType() > OP_SELL)
         continue;
      for(int d = 0; d < 2; d++)
        {
         int neuf   = Exposition(Symbol(), type, devises[d]);
         int ancien = Exposition(OrderSymbol(), OrderType(), devises[d]);
         if(neuf != 0 && neuf == ancien)
            return(true);
        }
     }
   return(false);
  }

//+------------------------------------------------------------------+
int Positions(bool tousLesSymboles)
  {
   int n = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderMagicNumber() != Magic || OrderType() > OP_SELL)
         continue;
      if(tousLesSymboles || OrderSymbol() == Symbol())
         n++;
     }
   return(n);
  }

//+------------------------------------------------------------------+
//| Lots pour perdre RisquePct du solde si le stop est touché        |
//+------------------------------------------------------------------+
double Lots(double distance, double risque)
  {
   double valeurTick = MarketInfo(Symbol(), MODE_TICKVALUE);
   double tailleTick = MarketInfo(Symbol(), MODE_TICKSIZE);
   double pas        = MarketInfo(Symbol(), MODE_LOTSTEP);
   double mini       = MarketInfo(Symbol(), MODE_MINLOT);
   double maxi       = MarketInfo(Symbol(), MODE_MAXLOT);
   if(valeurTick <= 0 || tailleTick <= 0 || pas <= 0 || distance <= 0)
      return(0);
   double perteParLot = distance / tailleTick * valeurTick;
   double lots = MathFloor((risque / perteParLot) / pas) * pas;
   if(lots < mini)
     {
      if(mini * perteParLot > 1.5 * risque)
        {
         Print("Trade écarté sur ", Symbol(), " : le lot minimum risquerait ",
               DoubleToString(mini * perteParLot, 2), " pour ", DoubleToString(risque, 2), " voulus");
         return(0);
        }
      lots = mini;
     }
   if(lots > maxi)
      lots = maxi;
   return(NormalizeDouble(lots, 2));
  }

//+------------------------------------------------------------------+
void Entrer(int sens, double distance)
  {
   if(Positions(false) > 0)
     {
      Print("Signal ignoré sur ", Symbol(), " : une position de l'automate y est déjà ouverte");
      return;
     }
   if(Positions(true) >= MaxPositionsTotal)
     {
      Print("Signal ignoré sur ", Symbol(), " : ", MaxPositionsTotal, " positions déjà ouvertes");
      return;
     }
   double risque = AccountBalance() * RisquePct / 100.0;
   if(MemePari(sens))
     {
      risque = risque / 2.0;
      Print("Même pari qu'une position ouverte : risque réduit de moitié");
     }
   double lots = Lots(distance, risque);
   if(lots <= 0)
      return;

   RefreshRates();
   double prix = (sens == 1 ? Ask : Bid);
   double niveauMini = MarketInfo(Symbol(), MODE_STOPLEVEL) * Point;
   if(distance < niveauMini)
      distance = niveauMini;
   double sl = (sens == 1 ? prix - distance : prix + distance);
   double tp = (sens == 1 ? prix + 2.0 * distance : prix - 2.0 * distance);
   int ticket = OrderSend(Symbol(), (sens == 1 ? OP_BUY : OP_SELL), lots, prix,
                          GlissementPoints, NormalizeDouble(sl, Digits),
                          NormalizeDouble(tp, Digits), "MarketLab Swing H4", Magic, 0,
                          (sens == 1 ? clrLimeGreen : clrRed));
   if(ticket < 0)
      Print("Échec de l'ordre sur ", Symbol(), " — erreur ", GetLastError());
   else
      Print("Position ouverte sur ", Symbol(), " : ", (sens == 1 ? "achat " : "vente "),
            DoubleToString(lots, 2), " lot, stop ", DoubleToString(sl, Digits),
            ", objectif ", DoubleToString(tp, Digits));
  }

//+------------------------------------------------------------------+
void GererDuree()
  {
   datetime limite = TimeCurrent() - DureeMaxJours * 86400;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      if(OrderMagicNumber() != Magic || OrderSymbol() != Symbol() || OrderType() > OP_SELL)
         continue;
      if(OrderOpenTime() > limite)
         continue;
      RefreshRates();
      double prix = (OrderType() == OP_BUY ? Bid : Ask);
      if(!OrderClose(OrderTicket(), OrderLots(), prix, GlissementPoints, clrYellow))
         Print("Échec de la sortie à 10 jours sur ", Symbol(), " — erreur ", GetLastError());
      else
         Print("Position fermée sur ", Symbol(), " : durée maximale de ", DureeMaxJours, " jours");
     }
  }
//+------------------------------------------------------------------+
