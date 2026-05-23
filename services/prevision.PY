"""
prevision.py
Génère les prévisions de prix du cacao à partir du modèle SARIMAX actif.
"""

import numpy as np
import pandas as pd
from datetime import datetime
from typing import Dict, List, Optional

from services.db_config import get_db
from services.syst_expert import charger_modele_actif
from services.data_provider import get_donnees_modelisation


# ─────────────────────────────────────────────
# Seuils d'alerte configurables
# ─────────────────────────────────────────────
SEUIL_BAS  = 2000.0   # USD/tonne → signal rouge si prix prévu < seuil bas
SEUIL_HAUT = 5000.0   # USD/tonne → signal rouge si prix prévu > seuil haut


def _determiner_signal(prix: float, seuil_bas: float, seuil_haut: float) -> str:
    """Retourne le signal d'alerte en fonction du prix prévu."""
    marge = 0.10  # 10% de marge pour le signal orange

    if prix < seuil_bas:
        return "rouge"
    elif prix < seuil_bas * (1 + marge):
        return "orange"
    elif prix > seuil_haut:
        return "rouge"
    elif prix > seuil_haut * (1 - marge):
        return "orange"
    return "vert"


# ─────────────────────────────────────────────
# Génération de la prévision
# ─────────────────────────────────────────────

def generer_prevision(
    horizon_mois: int = 6,
    seuil_bas: float  = SEUIL_BAS,
    seuil_haut: float = SEUIL_HAUT,
) -> Dict:
    """
    Génère une prévision sur `horizon_mois` mois à partir du modèle actif.

    Args:
        horizon_mois : nombre de mois à prévoir (1 à 24)
        seuil_bas    : seuil bas pour l'alerte (USD/tonne)
        seuil_haut   : seuil haut pour l'alerte (USD/tonne)

    Returns:
        dict avec statut, prévisions détaillées, et résumé
    """
    resultat = {
        "statut":     False,
        "message":    "",
        "horizon":    horizon_mois,
        "previsions": [],
        "resume":     {},
    }

    if horizon_mois < 1 or horizon_mois > 24:
        resultat["message"] = "L'horizon doit être compris entre 1 et 24 mois"
        return resultat

    # ── Charger le modèle actif ────────────────────
    modele_info = charger_modele_actif()
    if not modele_info:
        resultat["message"] = "Aucun modèle actif. Veuillez entraîner le système expert."
        return resultat

    fit       = modele_info["fit"]
    exog_cols = modele_info["exog_cols"]

    # ── Construire les exogènes futures ────────────
    # On utilise la moyenne des 12 derniers mois comme proxy climatique
    try:
        df_hist = get_donnees_modelisation()
        exog_future = _construire_exog_future(df_hist, exog_cols, horizon_mois)
    except Exception as e:
        resultat["message"] = f"Erreur construction variables exogènes : {e}"
        return resultat

    # ── Prévision SARIMAX ──────────────────────────
    try:
        forecast = fit.get_forecast(steps=horizon_mois, exog=exog_future)
        mean_pred = forecast.predicted_mean
        conf_int  = forecast.conf_int(alpha=0.05)  # Intervalle de confiance 95%
    except Exception as e:
        resultat["message"] = f"Erreur lors de la prévision : {e}"
        return resultat

    # ── Construire la réponse détaillée ───────────
    previsions = []
    with get_db() as conn:
        modele_id = modele_info["id"]

        for i, (date_prev, prix_prevu) in enumerate(mean_pred.items()):
            ic_bas   = float(conf_int.iloc[i, 0])
            ic_haut  = float(conf_int.iloc[i, 1])
            signal   = _determiner_signal(float(prix_prevu), seuil_bas, seuil_haut)

            entree = {
                "mois":       i + 1,
                "date":       str(date_prev.date()) if hasattr(date_prev, 'date') else str(date_prev),
                "prix_prevu": round(float(prix_prevu), 2),
                "ic_bas":     round(ic_bas, 2),
                "ic_haut":    round(ic_haut, 2),
                "signal":     signal,
            }
            previsions.append(entree)

            # Sauvegarder en BDD
            conn.execute(
                """
                INSERT INTO previsions
                    (modele_id, date_prev, horizon_m, prix_prevu, ic_bas, ic_haut, signal)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (modele_id, entree["date"], i + 1,
                 entree["prix_prevu"], ic_bas, ic_haut, signal),
            )

    # ── Résumé ─────────────────────────────────────
    prix_list = [p["prix_prevu"] for p in previsions]
    resultat.update({
        "statut":     True,
        "message":    f"Prévision générée sur {horizon_mois} mois",
        "previsions": previsions,
        "resume": {
            "prix_moyen":   round(np.mean(prix_list), 2),
            "prix_min":     round(np.min(prix_list), 2),
            "prix_max":     round(np.max(prix_list), 2),
            "signal_global": _signal_global(previsions),
            "modele_utilise": modele_info["nom"],
            "date_generation": datetime.now().isoformat(),
        },
    })
    return resultat


def _construire_exog_future(
    df_hist: pd.DataFrame,
    exog_cols: List[str],
    horizon: int
) -> pd.DataFrame:
    """
    Construit les variables exogènes futures par saisonnalité mensuelle.
    Utilise la moyenne des mêmes mois sur les 3 dernières années.
    """
    exog_hist = df_hist[exog_cols].copy()
    last_date = exog_hist.index[-1]

    future_dates = pd.date_range(
        start=last_date + pd.offsets.MonthBegin(1),
        periods=horizon,
        freq="MS",
    )

    rows = []
    for fd in future_dates:
        mois = fd.month
        # Moyenne du même mois sur les 3 dernières années
        meme_mois = exog_hist[exog_hist.index.month == mois].tail(3)
        if meme_mois.empty:
            meme_mois = exog_hist.tail(12)
        rows.append(meme_mois.mean().values)

    return pd.DataFrame(rows, columns=exog_cols, index=future_dates)


def _signal_global(previsions: List[Dict]) -> str:
    """Détermine le signal global à partir de tous les signaux."""
    signaux = [p["signal"] for p in previsions]
    if "rouge" in signaux:
        return "rouge"
    elif "orange" in signaux:
        return "orange"
    return "vert"


# ─────────────────────────────────────────────
# Historique des prévisions
# ─────────────────────────────────────────────

def get_historique_previsions(limit: int = 100) -> List[Dict]:
    """Retourne les dernières prévisions stockées en BDD."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT p.*, m.nom as modele_nom
            FROM previsions p
            LEFT JOIN modeles m ON p.modele_id = m.id
            ORDER BY p.created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_prevision_par_id(prevision_id: int) -> Optional[Dict]:
    """Retourne une prévision spécifique par son ID."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM previsions WHERE id = ?", (prevision_id,)
        ).fetchone()
    return dict(row) if row else None


def configurer_seuils(seuil_bas: float, seuil_haut: float) -> Dict:
    """Met à jour les seuils d'alerte globaux."""
    global SEUIL_BAS, SEUIL_HAUT
    if seuil_bas >= seuil_haut:
        return {"statut": False, "message": "Le seuil bas doit être inférieur au seuil haut"}
    SEUIL_BAS  = seuil_bas
    SEUIL_HAUT = seuil_haut
    return {
        "statut":    True,
        "message":   "Seuils mis à jour",
        "seuil_bas": SEUIL_BAS,
        "seuil_haut": SEUIL_HAUT,
    }