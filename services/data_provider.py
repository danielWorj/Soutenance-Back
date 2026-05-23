"""
data_provider.py
Récupère les données depuis les APIs externes et les stocke en base locale.

Sources :
  - Prix cacao     : Yahoo Finance via yfinance (CC=F futures)
  - Précipitations : NASA POWER API  (https://power.larc.nasa.gov)
  - ENSO/ONI       : NOAA CPC        (https://www.cpc.ncep.noaa.gov)
"""

import time
import requests
import numpy as np
import pandas as pd
from typing import Tuple
from services.db_config import get_db, init_db


# ─────────────────────────────────────────────
# Coordonnées des zones de production (NASA POWER)
# ─────────────────────────────────────────────
ZONES = {
    "cote_ivoire": {"lat": 7.0,  "lon": -6.0},
    "ghana":       {"lat": 6.5,  "lon": -1.5},
    "cameroun":    {"lat": 3.8,  "lon": 11.5},
}

# NASA POWER — précipitations journalières
NASA_POWER_URL  = "https://power.larc.nasa.gov/api/temporal/daily/point"
NASA_PARAMETRE  = "PRECTOTCORR"

# NOAA — indice ONI/ENSO
NOAA_ONI_URL    = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"

# Yahoo Finance — prix cacao futures
YAHOO_TICKER    = "CC=F"


# ─────────────────────────────────────────────
# 1. Prix du cacao — Yahoo Finance (yfinance)
# ─────────────────────────────────────────────

def fetch_prix_cacao(date_debut: str, date_fin: str) -> Tuple[bool, str, int]:
    """
    Récupère les prix journaliers du cacao via yfinance (ticker CC=F).
    Fallback sur NIB (ETF iPath) si CC=F échoue.

    Args:
        date_debut : format 'YYYY-MM-DD'
        date_fin   : format 'YYYY-MM-DD'
    """
    try:
        import yfinance as yf
    except ImportError:
        msg = "yfinance non installé. Exécutez : pip install yfinance"
        _log_import("yfinance", "prix_cacao", "echec", msg, 0)
        return False, msg, 0

    for ticker in [YAHOO_TICKER, "NIB"]:
        try:
            print(f"[INFO] Téléchargement prix cacao via yfinance ({ticker})...")
            obj = yf.Ticker(ticker)
            df  = obj.history(start=date_debut, end=date_fin, interval="1d")

            if df.empty:
                print(f"[AVERTISSEMENT] Aucune donnée pour {ticker}, tentative suivante...")
                continue

            df = df[["Close"]].copy()
            df.index = pd.to_datetime(df.index).tz_localize(None)
            df.index.name = "Date"
            df.rename(columns={"Close": "Prix_USD_tonne"}, inplace=True)
            df = df.reset_index()

            # Nettoyage : interpolation des valeurs manquantes
            df["Prix_USD_tonne"] = df["Prix_USD_tonne"].interpolate(method="linear")
            df = df.dropna(subset=["Prix_USD_tonne"])

            nb_inseres = 0
            with get_db() as conn:
                for _, row in df.iterrows():
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO prix_cacao (date, prix_usd, source)
                        VALUES (?, ?, ?)
                        """,
                        (row["Date"].strftime("%Y-%m-%d"), float(row["Prix_USD_tonne"]), f"yfinance-{ticker}"),
                    )
                    nb_inseres += 1

            _log_import("yfinance", "prix_cacao", "succes", f"{nb_inseres} lignes insérées", nb_inseres)
            return True, f"{nb_inseres} prix importés via yfinance ({ticker})", nb_inseres

        except Exception as e:
            print(f"[ERREUR] {ticker} : {e}")
            continue

    msg = "Échec import prix : tous les tickers yfinance ont échoué (CC=F, NIB)"
    _log_import("yfinance", "prix_cacao", "echec", msg, 0)
    return False, msg, 0


# ─────────────────────────────────────────────
# 2. Précipitations — NASA POWER API
# ─────────────────────────────────────────────

def fetch_precipitations(pays: str, date_debut: str, date_fin: str) -> Tuple[bool, str, int]:
    """
    Récupère les précipitations journalières via NASA POWER API (PRECTOTCORR).

    Args:
        pays       : 'cote_ivoire' | 'ghana' | 'cameroun'
        date_debut : format 'YYYY-MM-DD'
        date_fin   : format 'YYYY-MM-DD'
    """
    if pays not in ZONES:
        return False, f"Pays inconnu : {pays}", 0

    coords = ZONES[pays]

    # NASA POWER attend le format YYYYMMDD
    debut_nasa = date_debut.replace("-", "")
    fin_nasa   = date_fin.replace("-", "")

    params = {
        "parameters": NASA_PARAMETRE,
        "community":  "AG",
        "longitude":  coords["lon"],
        "latitude":   coords["lat"],
        "start":      debut_nasa,
        "end":        fin_nasa,
        "format":     "JSON",
    }

    for tentative in range(1, 4):
        try:
            print(f"[INFO] NASA POWER ({pays}) — tentative {tentative}/3...")
            resp = requests.get(NASA_POWER_URL, params=params, timeout=120)
            resp.raise_for_status()
            break
        except requests.exceptions.Timeout:
            print(f"[AVERTISSEMENT] Timeout tentative {tentative}")
            if tentative < 3:
                time.sleep(10 * tentative)
            else:
                msg = f"NASA POWER timeout après 3 tentatives ({pays})"
                _log_import(pays, "precipitations", "echec", msg, 0)
                return False, msg, 0
        except requests.exceptions.RequestException as e:
            msg = f"Erreur NASA POWER ({pays}) : {e}"
            _log_import(pays, "precipitations", "echec", msg, 0)
            return False, msg, 0

    try:
        data  = resp.json()
        serie = data["properties"]["parameter"][NASA_PARAMETRE]

        df = pd.DataFrame(list(serie.items()), columns=["date", "precip_mm"])
        df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")

        # Remplacer valeurs manquantes codées NASA (-999)
        df["precip_mm"] = df["precip_mm"].replace(-999.0, np.nan)
        df["precip_mm"] = df["precip_mm"].interpolate(method="linear")
        df["precip_mm"] = df["precip_mm"].clip(lower=0)
        df = df.dropna(subset=["precip_mm"])

        nb_inseres = 0
        with get_db() as conn:
            for _, row in df.iterrows():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO precipitations (date, pays, precip_mm, source)
                    VALUES (?, ?, ?, 'NASA-POWER')
                    """,
                    (row["date"].strftime("%Y-%m-%d"), pays, round(float(row["precip_mm"]), 3)),
                )
                nb_inseres += 1

        _log_import(pays, "precipitations", "succes", f"{nb_inseres} lignes insérées", nb_inseres)
        return True, f"{nb_inseres} jours de précipitations importés ({pays})", nb_inseres

    except (KeyError, ValueError) as e:
        msg = f"Erreur parsing NASA POWER ({pays}) : {e}"
        _log_import(pays, "precipitations", "echec", msg, 0)
        return False, msg, 0


def fetch_toutes_precipitations(date_debut: str, date_fin: str) -> Tuple[bool, str, int]:
    """Récupère les précipitations pour les 3 pays. Pause de 5s entre chaque appel NASA."""
    total   = 0
    erreurs = []

    for i, pays in enumerate(ZONES):
        if i > 0:
            time.sleep(5)  # Respecter le rate limit NASA POWER
        ok, msg, nb = fetch_precipitations(pays, date_debut, date_fin)
        if ok:
            total += nb
        else:
            erreurs.append(msg)

    if erreurs:
        return False, " | ".join(erreurs), total

    return True, f"Précipitations importées (3 pays, NASA POWER) : {total} lignes", total


# ─────────────────────────────────────────────
# 3. ENSO/ONI — NOAA CPC
# ─────────────────────────────────────────────

def fetch_enso_oni(date_debut: str = None, date_fin: str = None) -> Tuple[bool, str, int]:
    """
    Récupère l'indice ONI mensuel depuis NOAA CPC.
    Source : https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt
    """
    SAISON_VERS_MOIS = {
        "DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4,
        "AMJ": 5, "MJJ": 6, "JJA": 7, "JAS": 8,
        "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12,
    }

    headers = {"User-Agent": "Mozilla/5.0 (compatible; Python-requests; research)"}

    try:
        print("[INFO] Téléchargement ENSO/ONI depuis NOAA CPC...")
        resp = requests.get(NOAA_ONI_URL, timeout=30, headers=headers)
        resp.raise_for_status()

        lignes = []
        for ligne in resp.text.strip().split("\n"):
            ligne = ligne.strip()
            if not ligne or ligne.startswith("SEAS") or ligne.startswith("#"):
                continue
            parties = ligne.split()
            if len(parties) < 4:
                continue
            try:
                saison   = parties[0]
                annee    = int(parties[1])
                anomalie = float(parties[3])
                mois     = SAISON_VERS_MOIS.get(saison)
                if mois is None:
                    continue
                lignes.append({
                    "date":       pd.Timestamp(year=annee, month=mois, day=1),
                    "oni":        anomalie,
                    "saison":     saison,
                    "phase_enso": _classifier_enso(anomalie),
                })
            except (ValueError, IndexError):
                continue

        df = pd.DataFrame(lignes).sort_values("date").drop_duplicates(subset="date")

        if date_debut:
            df = df[df["date"] >= pd.to_datetime(date_debut)]
        if date_fin:
            df = df[df["date"] <= pd.to_datetime(date_fin)]

        nb_inseres = 0
        with get_db() as conn:
            for _, row in df.iterrows():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO indice_enso (date, oni, saison, phase_enso)
                    VALUES (?, ?, ?, ?)
                    """,
                    (row["date"].strftime("%Y-%m-%d"), float(row["oni"]),
                     row["saison"], row["phase_enso"]),
                )
                nb_inseres += 1

        _log_import("NOAA-CPC", "enso_oni", "succes", f"{nb_inseres} lignes insérées", nb_inseres)
        return True, f"{nb_inseres} mois ENSO/ONI importés (NOAA CPC)", nb_inseres

    except Exception as e:
        msg = f"Erreur import ENSO/ONI : {e}"
        _log_import("NOAA-CPC", "enso_oni", "echec", msg, 0)
        return False, msg, 0


def _classifier_enso(oni: float) -> str:
    if oni >= 0.5:
        return "El Niño"
    elif oni <= -0.5:
        return "La Niña"
    return "Neutre"


# ─────────────────────────────────────────────
# 4. Import depuis CSV locaux (fallback)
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
                    (row["Date"].strftime("%Y-%m-%d"), pays,
                     float(row["Precipitation_mm_jour"])),
                )
                nb_inseres += 1

        _log_import("CSV", f"precipitations_{pays}", "succes", f"{nb_inseres} lignes", nb_inseres)
        return True, f"{nb_inseres} précipitations importées ({pays})", nb_inseres

    except Exception as e:
        msg = f"Erreur import CSV précipitations ({pays}) : {e}"
        _log_import("CSV", f"precipitations_{pays}", "echec", msg, 0)
        return False, msg, 0


# ─────────────────────────────────────────────
# 5. Lecture des données pour la modélisation
# ─────────────────────────────────────────────

def get_donnees_modelisation(date_debut: str = None, date_fin: str = None) -> pd.DataFrame:
    """
    Retourne un DataFrame mensuel fusionné :
    date | prix_usd | precip_ci | precip_ghana | precip_cameroun
    Prêt à être consommé par syst_expert.py
    """
    with get_db() as conn:
        prix = pd.read_sql(
            """
            SELECT strftime('%Y-%m', date) AS mois, AVG(prix_usd) AS prix_usd
            FROM prix_cacao
            GROUP BY mois ORDER BY mois
            """,
            conn,
        )
        precip = pd.read_sql(
            """
            SELECT strftime('%Y-%m', date) AS mois, pays, SUM(precip_mm) AS precip_mm
            FROM precipitations
            GROUP BY mois, pays ORDER BY mois
            """,
            conn,
        )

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
        pass