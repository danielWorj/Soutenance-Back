"""
data_provider.py
Récupère les données depuis les APIs externes (Open-Meteo, ICCO/FAO)
et les stocke en base de données locale.
"""

import requests
import pandas as pd
from datetime import datetime, date
from typing import Tuple
from services.db_config import get_db, init_db


# ─────────────────────────────────────────────
# Coordonnées des zones de production
# ─────────────────────────────────────────────
ZONES = {
    "cote_ivoire": {"latitude": 6.8276,  "longitude": -5.2893},
    "ghana":       {"latitude": 7.9465,  "longitude": -1.0232},
    "cameroun":    {"latitude": 3.8480,  "longitude": 11.5021},
}

# URL de base Open-Meteo Archive (données historiques gratuites)
OPEN_METEO_URL = "https://archive-api.open-meteo.com/v1/archive"

# URL FAO GIEWS pour les prix (fallback CSV public)
FAO_PRIX_URL = (
    "https://raw.githubusercontent.com/datasets/cocoa-prices/main/data/monthly.csv"
)


# ─────────────────────────────────────────────
# Précipitations via Open-Meteo
# ─────────────────────────────────────────────

def fetch_precipitations(pays: str, date_debut: str, date_fin: str) -> Tuple[bool, str, int]:
    """
    Récupère les précipitations journalières pour un pays donné
    et les stocke en BDD.

    Args:
        pays       : 'cote_ivoire' | 'ghana' | 'cameroun'
        date_debut : format 'YYYY-MM-DD'
        date_fin   : format 'YYYY-MM-DD'

    Returns:
        (succes: bool, message: str, nb_lignes: int)
    """
    if pays not in ZONES:
        return False, f"Pays inconnu : {pays}", 0

    coords = ZONES[pays]
    params = {
        "latitude":        coords["latitude"],
        "longitude":       coords["longitude"],
        "start_date":      date_debut,
        "end_date":        date_fin,
        "daily":           "precipitation_sum",
        "timezone":        "Africa/Abidjan",
    }

    try:
        resp = requests.get(OPEN_METEO_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        dates  = data["daily"]["time"]
        valeurs = data["daily"]["precipitation_sum"]

        nb_inseres = 0
        with get_db() as conn:
            for d, v in zip(dates, valeurs):
                if v is None:
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO precipitations (date, pays, precip_mm, source)
                    VALUES (?, ?, ?, 'Open-Meteo')
                    """,
                    (d, pays, round(v, 3)),
                )
                nb_inseres += 1

        _log_import(pays, "precipitations", "succes", f"{nb_inseres} lignes insérées", nb_inseres)
        return True, f"{nb_inseres} lignes de précipitations importées ({pays})", nb_inseres

    except requests.RequestException as e:
        msg = f"Erreur API Open-Meteo ({pays}) : {e}"
        _log_import(pays, "precipitations", "echec", msg, 0)
        return False, msg, 0
    except Exception as e:
        msg = f"Erreur inattendue ({pays}) : {e}"
        _log_import(pays, "precipitations", "echec", msg, 0)
        return False, msg, 0


def fetch_toutes_precipitations(date_debut: str, date_fin: str) -> Tuple[bool, str, int]:
    """Récupère les précipitations pour les 3 pays en une seule opération."""
    total = 0
    erreurs = []

    for pays in ZONES:
        ok, msg, nb = fetch_precipitations(pays, date_debut, date_fin)
        if ok:
            total += nb
        else:
            erreurs.append(msg)

    if erreurs:
        return False, " | ".join(erreurs), total

    return True, f"Précipitations importées pour 3 pays : {total} lignes au total", total


# ─────────────────────────────────────────────
# Prix du cacao via FAO / CSV public
# ─────────────────────────────────────────────

def fetch_prix_cacao(date_debut: str, date_fin: str) -> Tuple[bool, str, int]:
    """
    Récupère les prix mensuels du cacao depuis une source publique
    et les stocke en BDD.

    Returns:
        (succes: bool, message: str, nb_lignes: int)
    """
    try:
        resp = requests.get(FAO_PRIX_URL, timeout=30)
        resp.raise_for_status()

        from io import StringIO
        df = pd.read_csv(StringIO(resp.text))

        # Normalisation des colonnes (adapter selon la source réelle)
        df.columns = [c.strip().lower() for c in df.columns]
        date_col  = [c for c in df.columns if "date" in c or "month" in c][0]
        prix_col  = [c for c in df.columns if "price" in c or "prix" in c][0]

        df["date_parsed"] = pd.to_datetime(df[date_col], errors="coerce")
        df = df.dropna(subset=["date_parsed"])
        df = df[
            (df["date_parsed"] >= pd.to_datetime(date_debut)) &
            (df["date_parsed"] <= pd.to_datetime(date_fin))
        ]

        nb_inseres = 0
        with get_db() as conn:
            for _, row in df.iterrows():
                d = row["date_parsed"].strftime("%Y-%m-%d")
                p = float(row[prix_col])
                conn.execute(
                    """
                    INSERT OR REPLACE INTO prix_cacao (date, prix_usd, source)
                    VALUES (?, ?, 'FAO-GIEWS')
                    """,
                    (d, p),
                )
                nb_inseres += 1

        _log_import("FAO", "prix_cacao", "succes", f"{nb_inseres} lignes insérées", nb_inseres)
        return True, f"{nb_inseres} prix importés", nb_inseres

    except Exception as e:
        msg = f"Erreur import prix cacao : {e}"
        _log_import("FAO", "prix_cacao", "echec", msg, 0)
        return False, msg, 0


# ─────────────────────────────────────────────
# Chargement depuis CSV local (fallback)
# ─────────────────────────────────────────────

def import_csv_prix(filepath: str) -> Tuple[bool, str, int]:
    """
    Importe les prix depuis un fichier CSV local.
    Format attendu : Date, Prix_USD_tonne
    """
    try:
        df = pd.read_csv(filepath, parse_dates=["Date"])
        df.columns = [c.strip() for c in df.columns]
        nb_inseres = 0

        with get_db() as conn:
            for _, row in df.iterrows():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO prix_cacao (date, prix_usd, source)
                    VALUES (?, ?, 'CSV')
                    """,
                    (row["Date"].strftime("%Y-%m-%d"), float(row["Prix_USD_tonne"])),
                )
                nb_inseres += 1

        _log_import("CSV", "prix_cacao", "succes", f"{nb_inseres} lignes", nb_inseres)
        return True, f"{nb_inseres} prix importés depuis CSV", nb_inseres

    except Exception as e:
        msg = f"Erreur import CSV prix : {e}"
        _log_import("CSV", "prix_cacao", "echec", msg, 0)
        return False, msg, 0


def import_csv_precipitations(filepath: str, pays: str) -> Tuple[bool, str, int]:
    """
    Importe les précipitations depuis un fichier CSV local.
    Format attendu : Date, Precipitation_mm_jour
    """
    try:
        df = pd.read_csv(filepath, parse_dates=["Date"])
        nb_inseres = 0

        with get_db() as conn:
            for _, row in df.iterrows():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO precipitations (date, pays, precip_mm, source)
                    VALUES (?, ?, ?, 'CSV')
                    """,
                    (row["Date"].strftime("%Y-%m-%d"), pays, float(row["Precipitation_mm_jour"])),
                )
                nb_inseres += 1

        _log_import("CSV", f"precipitations_{pays}", "succes", f"{nb_inseres} lignes", nb_inseres)
        return True, f"{nb_inseres} précipitations importées ({pays})", nb_inseres

    except Exception as e:
        msg = f"Erreur import CSV précipitations ({pays}) : {e}"
        _log_import("CSV", f"precipitations_{pays}", "echec", msg, 0)
        return False, msg, 0


# ─────────────────────────────────────────────
# Lecture des données pour le modèle
# ─────────────────────────────────────────────

def get_donnees_modelisation(date_debut: str = None, date_fin: str = None) -> pd.DataFrame:
    """
    Retourne un DataFrame mensuel fusionné :
    date | prix_mensuel | precip_ci | precip_ghana | precip_cameroun
    Prêt à être consommé par syst_expert.py
    """
    with get_db() as conn:
        # Prix : agrégation mensuelle (moyenne)
        prix = pd.read_sql(
            """
            SELECT strftime('%Y-%m', date) AS mois, AVG(prix_usd) AS prix_usd
            FROM prix_cacao
            GROUP BY mois ORDER BY mois
            """,
            conn,
        )

        # Précipitations : somme mensuelle par pays
        precip = pd.read_sql(
            """
            SELECT strftime('%Y-%m', date) AS mois, pays, SUM(precip_mm) AS precip_mm
            FROM precipitations
            GROUP BY mois, pays ORDER BY mois
            """,
            conn,
        )

    # Pivot précipitations
    precip_pivot = precip.pivot(index="mois", columns="pays", values="precip_mm").reset_index()
    precip_pivot.columns.name = None
    precip_pivot = precip_pivot.rename(columns={
        "cote_ivoire": "precip_ci",
        "ghana":       "precip_ghana",
        "cameroun":    "precip_cameroun",
    })

    df = pd.merge(prix, precip_pivot, on="mois", how="inner")
    df["date"] = pd.to_datetime(df["mois"] + "-01")
    df = df.drop(columns=["mois"]).set_index("date").sort_index()

    if date_debut:
        df = df[df.index >= date_debut]
    if date_fin:
        df = df[df.index <= date_fin]

    return df


def get_historique_imports() -> list:
    """Retourne les 50 derniers logs d'import."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM logs_import ORDER BY created_at DESC LIMIT 50"
        ).fetchall()
    return [dict(r) for r in rows]


# ─────────────────────────────────────────────
# Utilitaire interne
# ─────────────────────────────────────────────

def _log_import(source: str, type_data: str, statut: str, message: str, nb_lignes: int):
    """Enregistre un log d'import en BDD."""
    try:
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO logs_import (source, type_data, statut, message, nb_lignes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (source, type_data, statut, message, nb_lignes),
            )
    except Exception:
        pass  # Ne pas bloquer si le log échoue