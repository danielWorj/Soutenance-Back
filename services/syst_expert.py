"""
syst_expert.py
Système expert d'entraînement automatique du modèle SARIMAX.
Étapes : diagnostic → sélection ordres → entraînement → validation → persistance
"""

import os
import pickle
import warnings
import itertools
import numpy as np
import pandas as pd
from datetime import datetime
from typing import Dict, Tuple, Optional

from statsmodels.tsa.statespace.sarimax import SARIMAX
from statsmodels.tsa.stattools import adfuller, kpss
from statsmodels.stats.diagnostic import acorr_ljungbox
from sklearn.metrics import mean_absolute_error, mean_squared_error

from services.db_config import get_db
from services.data_provider import get_donnees_modelisation

warnings.filterwarnings("ignore")

# Dossier de sauvegarde des modèles
BASE_DIR   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR  = os.path.join(BASE_DIR, "model")
os.makedirs(MODEL_DIR, exist_ok=True)


# ─────────────────────────────────────────────
# 1. Diagnostic de stationnarité
# ─────────────────────────────────────────────

def tester_stationnarite(serie: pd.Series) -> Dict:
    """
    Teste la stationnarité via ADF et KPSS.
    Retourne un résumé et le nombre de différenciations recommandé.
    """
    resultats = {}

    # Test ADF
    adf_res = adfuller(serie.dropna(), autolag="AIC")
    resultats["adf_statistic"] = float(round(adf_res[0], 4))
    resultats["adf_pvalue"]    = float(round(adf_res[1], 4))
    resultats["adf_stationnaire"] = bool(adf_res[1] < 0.05)

    # Test KPSS
    try:
        kpss_res = kpss(serie.dropna(), regression="c", nlags="auto")
        resultats["kpss_statistic"] = float(round(kpss_res[0], 4))
        resultats["kpss_pvalue"]    = float(round(kpss_res[1], 4))
        resultats["kpss_stationnaire"] = bool(kpss_res[1] >= 0.05)
    except Exception:
        resultats["kpss_stationnaire"] = bool(resultats["adf_stationnaire"])

    # Recommandation d = nombre de différenciations
    if resultats["adf_stationnaire"] and resultats.get("kpss_stationnaire", True):
        resultats["d_recommande"] = int(0)
    else:
        # Tester sur la série différenciée
        diff1 = serie.diff().dropna()
        adf_d1 = adfuller(diff1, autolag="AIC")
        resultats["d_recommande"] = int(1 if adf_d1[1] < 0.05 else 2)

    return resultats


# ─────────────────────────────────────────────
# 2. Sélection automatique des ordres (AIC)
# ─────────────────────────────────────────────

def selectionner_ordres(
    serie: pd.Series,
    exog: pd.DataFrame,
    d: int = 1,
    s: int = 12,
    max_p: int = 3,
    max_q: int = 3,
) -> Tuple[tuple, tuple, float]:
    """
    Grid search sur (p,d,q)(P,D,Q,s) en minimisant l'AIC.

    Returns:
        ordre      : (p, d, q)
        ordre_sais : (P, D, Q, s)
        aic        : meilleur AIC
    """
    meilleur_aic   = np.inf
    meilleur_ordre = (1, d, 1)
    meilleur_sais  = (1, 1, 0, s)

    p_range = range(0, max_p + 1)
    q_range = range(0, max_q + 1)
    P_range = range(0, 2)
    Q_range = range(0, 2)

    for p, q, P, Q in itertools.product(p_range, q_range, P_range, Q_range):
        try:
            model = SARIMAX(
                serie,
                exog=exog,
                order=(p, d, q),
                seasonal_order=(P, 1, Q, s),
                enforce_stationarity=False,
                enforce_invertibility=False,
            )
            res = model.fit(disp=False, maxiter=100)
            if res.aic < meilleur_aic:
                meilleur_aic   = res.aic
                meilleur_ordre = (p, d, q)
                meilleur_sais  = (P, 1, Q, s)
        except Exception:
            continue

    return meilleur_ordre, meilleur_sais, round(meilleur_aic, 2)


# ─────────────────────────────────────────────
# 3. Validation du modèle
# ─────────────────────────────────────────────

def valider_modele(modele_fit, serie: pd.Series, exog: pd.DataFrame) -> Dict:
    """
    Calcule MAE, RMSE, MAPE sur les résidus in-sample.
    """
    pred     = modele_fit.fittedvalues
    observed = serie.loc[pred.index]

    mae  = mean_absolute_error(observed, pred)
    rmse = np.sqrt(mean_squared_error(observed, pred))
    mape = np.mean(np.abs((observed - pred) / observed.replace(0, np.nan))) * 100

    # Test de Ljung-Box sur les résidus
    lb_test = acorr_ljungbox(modele_fit.resid, lags=[10], return_df=True)
    residus_ok = bool(lb_test["lb_pvalue"].iloc[0] > 0.05)

    return {
        "mae":        round(float(mae), 2),
        "rmse":       round(float(rmse), 2),
        "mape":       round(float(mape), 2),
        "residus_ok": residus_ok,
        "bic":        round(float(modele_fit.bic), 2),
        "aic":        round(float(modele_fit.aic), 2),
    }


# ─────────────────────────────────────────────
# 4. Entraînement complet (orchestrateur)
# ─────────────────────────────────────────────

def entrainer_modele(
    date_debut: str = None,
    date_fin: str   = None,
    saisonnalite: int = 12,
) -> Dict:
    """
    Lance le cycle complet du système expert :
    données → diagnostic → sélection → entraînement → validation → sauvegarde

    Returns:
        dict avec statut, paramètres, métriques et identifiant du modèle
    """
    rapport = {
        "statut": False,
        "message": "",
        "modele_id": None,
        "parametres": {},
        "metriques": {},
        "diagnostic": {},
    }

    # ── Étape 1 : Charger les données ──────────────
    try:
        df = get_donnees_modelisation(date_debut, date_fin)
        if df.empty or len(df) < 24:
            rapport["message"] = "Données insuffisantes (minimum 24 mois requis)"
            return rapport
    except Exception as e:
        rapport["message"] = f"Erreur chargement données : {e}"
        return rapport

    serie = df["prix_usd"]
    exog  = df[["precip_ci", "precip_ghana", "precip_cameroun"]].ffill().bfill()

    # ── Étape 2 : Diagnostic stationnarité ─────────
    diag = tester_stationnarite(serie)
    rapport["diagnostic"] = diag
    d = diag["d_recommande"]

    # ── Étape 3 : Sélection des ordres ─────────────
    try:
        ordre, ordre_sais, aic_init = selectionner_ordres(
            serie, exog, d=d, s=saisonnalite
        )
    except Exception as e:
        rapport["message"] = f"Erreur sélection ordres : {e}"
        return rapport

    # ── Étape 4 : Entraînement final ───────────────
    try:
        model_final = SARIMAX(
            serie,
            exog=exog,
            order=ordre,
            seasonal_order=ordre_sais,
            enforce_stationarity=False,
            enforce_invertibility=False,
        )
        fit = model_final.fit(disp=False, maxiter=200)
    except Exception as e:
        rapport["message"] = f"Erreur entraînement SARIMAX : {e}"
        return rapport

    # ── Étape 5 : Validation ───────────────────────
    metriques = valider_modele(fit, serie, exog)

    # ── Étape 6 : Sauvegarde fichier ───────────────
    ts          = datetime.now().strftime("%Y%m%d_%H%M%S")
    nom_modele  = f"sarimax_{ts}"
    fichier     = os.path.join(MODEL_DIR, f"{nom_modele}.pkl")

    with open(fichier, "wb") as f:
        pickle.dump({
            "fit":        fit,
            "ordre":      ordre,
            "ordre_sais": ordre_sais,
            "exog_cols":  list(exog.columns),
            "date_fin":   str(serie.index[-1].date()),
        }, f)

    # ── Étape 7 : Persistance BDD ──────────────────
    p, d_ord, q   = ordre
    P, D, Q, s    = ordre_sais

    with get_db() as conn:
        # Désactiver l'ancien modèle actif
        conn.execute("UPDATE modeles SET actif = 0")

        cur = conn.execute(
            """
            INSERT INTO modeles
                (nom, ordre_p, ordre_d, ordre_q, ordre_sp, ordre_sd, ordre_sq,
                 saisonnalite, aic, bic, mae, rmse, mape,
                 date_debut, date_fin, fichier_modele, actif)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
            """,
            (
                nom_modele, p, d_ord, q, P, D, Q, s,
                metriques["aic"], metriques["bic"],
                metriques["mae"], metriques["rmse"], metriques["mape"],
                str(serie.index[0].date()), str(serie.index[-1].date()),
                fichier,
            ),
        )
        modele_id = cur.lastrowid

    rapport.update({
        "statut":    True,
        "message":   f"Modèle entraîné avec succès ({nom_modele})",
        "modele_id": modele_id,
        "parametres": {
            "ordre":      ordre,
            "ordre_sais": ordre_sais,
            "saisonnalite": s,
        },
        "metriques": metriques,
    })
    return rapport


# ─────────────────────────────────────────────
# 5. Chargement du modèle actif
# ─────────────────────────────────────────────

def charger_modele_actif() -> Optional[Dict]:
    """
    Charge le modèle SARIMAX actif depuis le fichier pickle.
    Retourne None si aucun modèle disponible.
    """
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM modeles WHERE actif = 1 ORDER BY created_at DESC LIMIT 1"
        ).fetchone()

    if not row:
        return None

    modele_info = dict(row)
    fichier = modele_info["fichier_modele"]

    if not os.path.exists(fichier):
        return None

    with open(fichier, "rb") as f:
        contenu = pickle.load(f)

    modele_info["fit"]       = contenu["fit"]
    modele_info["exog_cols"] = contenu["exog_cols"]
    modele_info["date_fin"]  = contenu["date_fin"]
    return modele_info


def get_historique_modeles() -> list:
    """Retourne l'historique de tous les modèles entraînés."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM modeles ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_statut_systeme() -> Dict:
    """Retourne le statut global du système expert."""
    with get_db() as conn:
        modele = conn.execute(
            "SELECT * FROM modeles WHERE actif = 1"
        ).fetchone()
        nb_prix = conn.execute("SELECT COUNT(*) FROM prix_cacao").fetchone()[0]
        nb_precip = conn.execute("SELECT COUNT(*) FROM precipitations").fetchone()[0]

    return {
        "modele_actif": dict(modele) if modele else None,
        "nb_prix_disponibles": nb_prix,
        "nb_precipitations_disponibles": nb_precip,
        "pret_pour_entrainement": nb_prix >= 24 and nb_precip >= 24,
    }