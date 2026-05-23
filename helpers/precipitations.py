"""
Fichier 2-4 : Récupération des précipitations journalières via NASA POWER API
Pays couverts : Côte d'Ivoire, Ghana, Cameroun
Sortie   :
    precipitations_cote_divoire.csv
    precipitations_ghana.csv
    precipitations_cameroun.csv

Documentation API : https://power.larc.nasa.gov/api/temporal/daily/point
"""

import requests
import pandas as pd
import numpy as np
import time
from datetime import datetime

# ─── Configuration des pays ───────────────────────────────────────────────────
# Coordonnées : centroïde approximatif de la zone de culture du cacao
PAYS_CONFIG = {
    "cote_divoire": {
        "lat": 7.0,       # Centre-ouest, principale zone cacaoyère
        "lon": -6.0,
        "nom_affichage": "Côte d'Ivoire",
        "fichier": "precipitations_cote_divoire.csv",
    },
    "ghana": {
        "lat": 6.5,       # Région d'Ashanti / Brong-Ahafo
        "lon": -1.5,
        "nom_affichage": "Ghana",
        "fichier": "precipitations_ghana.csv",
    },
    "cameroun": {
        "lat": 3.8,       # Sud et Centre, zones cacaoyères
        "lon": 11.5,
        "nom_affichage": "Cameroun",
        "fichier": "precipitations_cameroun.csv",
    },
}

DATE_DEBUT     = "19990101"   # Format YYYYMMDD pour NASA POWER
DATE_FIN       = "20250417"
PARAMETRE_PREC = "PRECTOTCORR"   # Précipitations corrigées (mm/jour)
URL_BASE_NASA  = "https://power.larc.nasa.gov/api/temporal/daily/point"


# ─── Fonctions utilitaires ────────────────────────────────────────────────────
def construire_url_nasa(lat: float, lon: float, debut: str, fin: str) -> str:
    """Construit l'URL de requête pour l'API NASA POWER."""
    params = {
        "parameters": PARAMETRE_PREC,
        "community": "AG",       # Agriculture
        "longitude": lon,
        "latitude": lat,
        "start": debut,
        "end": fin,
        "format": "JSON",
    }
    param_str = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{URL_BASE_NASA}?{param_str}"


def telecharger_nasa_power(lat: float, lon: float, nom_pays: str,
                            debut: str = DATE_DEBUT, fin: str = DATE_FIN,
                            nb_tentatives: int = 3) -> pd.DataFrame:
    """
    Interroge l'API NASA POWER et retourne un DataFrame journalier.
    Colonnes : [Date, Precipitation_mm_jour]
    """
    url = construire_url_nasa(lat, lon, debut, fin)
    print(f"[INFO] Requête NASA POWER pour {nom_pays} ...")
    print(f"       URL : {url[:80]}...")

    for tentative in range(1, nb_tentatives + 1):
        try:
            reponse = requests.get(url, timeout=120)
            reponse.raise_for_status()
            break
        except requests.exceptions.Timeout:
            print(f"[AVERTISSEMENT] Timeout (tentative {tentative}/{nb_tentatives})")
            time.sleep(10 * tentative)
        except requests.exceptions.HTTPError as e:
            print(f"[ERREUR HTTP] {e}")
            raise
        except requests.exceptions.ConnectionError as e:
            print(f"[ERREUR CONNEXION] {e}")
            if tentative == nb_tentatives:
                raise
            time.sleep(15)
    else:
        raise RuntimeError(f"Impossible de joindre NASA POWER après {nb_tentatives} tentatives.")

    donnees_json = reponse.json()

    # Extraction des données dans la réponse JSON
    try:
        serie = donnees_json["properties"]["parameter"][PARAMETRE_PREC]
    except KeyError:
        raise ValueError(
            f"Structure JSON inattendue. Clés disponibles : {list(donnees_json.keys())}"
        )

    # Conversion en DataFrame
    df = pd.DataFrame(list(serie.items()), columns=["Date", "Precipitation_mm_jour"])
    df["Date"] = pd.to_datetime(df["Date"], format="%Y%m%d")

    # Remplacer les valeurs manquantes codées par NASA (-999)
    df["Precipitation_mm_jour"] = df["Precipitation_mm_jour"].replace(-999.0, np.nan)

    nb_nan = df["Precipitation_mm_jour"].isna().sum()
    if nb_nan > 0:
        print(f"[AVERTISSEMENT] {nb_nan} valeurs manquantes → interpolation linéaire")
        df["Precipitation_mm_jour"] = df["Precipitation_mm_jour"].interpolate(method="linear")

    # Forcer les précipitations non-négatives
    df["Precipitation_mm_jour"] = df["Precipitation_mm_jour"].clip(lower=0)

    df = df.sort_values("Date").reset_index(drop=True)
    print(
        f"[OK] {len(df)} jours récupérés "
        f"({df['Date'].min().date()} → {df['Date'].max().date()})"
    )
    return df


def agreger_mensuel_vers_journalier(df: pd.DataFrame) -> pd.DataFrame:
    """
    Si on ne dispose que de données mensuelles (total mensuel),
    désagrège vers un total journalier estimé (total_mensuel / nb_jours_mois).
    Attendu : colonnes [Date (1er du mois), Precipitation_mm_mois]
    """
    print("[INFO] Désagrégation mensuelle → journalière")
    lignes = []
    for _, row in df.iterrows():
        mois = pd.Period(row["Date"], "M")
        jours_mois = mois.days_in_month
        val_jour = row["Precipitation_mm_mois"] / jours_mois
        for jour in pd.date_range(start=mois.start_time, periods=jours_mois, freq="D"):
            lignes.append({"Date": jour, "Precipitation_mm_jour": val_jour})
    return pd.DataFrame(lignes)


def sauvegarder(df: pd.DataFrame, chemin: str) -> None:
    df.to_csv(chemin, index=False, date_format="%Y-%m-%d", float_format="%.3f")
    print(f"[SAUVEGARDE] {chemin} ({len(df)} lignes)")


# ─── Pipeline principal ───────────────────────────────────────────────────────
def recuperer_precipitations_pays(code_pays: str) -> pd.DataFrame:
    """
    Télécharge et sauvegarde les précipitations pour un pays donné.
    """
    config = PAYS_CONFIG[code_pays]
    print(f"\n{'='*60}")
    print(f" PRÉCIPITATIONS — {config['nom_affichage'].upper()}")
    print(f"{'='*60}")

    df = telecharger_nasa_power(
        lat=config["lat"],
        lon=config["lon"],
        nom_pays=config["nom_affichage"],
    )

    print(f"\n[STATS] Précipitations {config['nom_affichage']} :")
    print(df["Precipitation_mm_jour"].describe().round(3))

    sauvegarder(df, config["fichier"])
    return df


def main():
    """Télécharge les précipitations pour les trois pays."""
    resultats = {}
    for code in PAYS_CONFIG:
        try:
            resultats[code] = recuperer_precipitations_pays(code)
        except Exception as e:
            print(f"\n[ERREUR] Échec pour {code} : {e}")
            print(
                "  → Vérifiez votre connexion Internet ou consultez :\n"
                "    https://power.larc.nasa.gov/data-access-viewer/"
            )

    print(f"\n{'='*60}")
    print(" RÉSUMÉ")
    print(f"{'='*60}")
    for code, df in resultats.items():
        config = PAYS_CONFIG[code]
        print(
            f"  {config['nom_affichage']:20s} : {len(df):6d} jours  "
            f"({df['Date'].min().date()} → {df['Date'].max().date()})  "
            f"→ {config['fichier']}"
        )

    return resultats


if __name__ == "__main__":
    donnees_precipitations = main()
