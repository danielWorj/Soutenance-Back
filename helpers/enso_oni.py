"""
Fichier 5 : Récupération de l'indice ENSO/ONI (1999–2025)
Source  : NOAA Climate Prediction Center
URL     : https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt
Format  : Série temporelle mensuelle
Sortie  : indice_enso_oni.csv
"""

import requests
import pandas as pd
import numpy as np
import io
from datetime import datetime

# ─── URLs des sources NOAA ────────────────────────────────────────────────────
URLS_NOAA = {
    "oni_ascii": "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt",
    "oni_ersst":  "https://www.cpc.ncep.noaa.gov/data/indices/sstoi.indices",
    "enso_monthly": "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/ensostuff/detrend.nino34.ascii.txt",
}

DATE_DEBUT     = 1999
DATE_FIN       = 2025
FICHIER_SORTIE = "indice_enso_oni.csv"

# Seuils ENSO (classification standard NOAA)
SEUIL_EL_NINO  =  0.5
SEUIL_LA_NINA  = -0.5


# ─── Parsing du fichier ONI principal ─────────────────────────────────────────
def parser_oni_ascii(texte: str) -> pd.DataFrame:
    """
    Parse le fichier oni.ascii.txt de NOAA.
    Format : SEAS YR TOTAL ANOM
    Exemple : DJF 1950  23.2  -0.8
    """
    # Dictionnaire pour convertir les saisons en mois (mois central)
    SAISON_VERS_MOIS = {
        "DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4,
        "AMJ": 5, "MJJ": 6, "JJA": 7, "JAS": 8,
        "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12,
    }

    lignes = []
    for ligne in texte.strip().split("\n"):
        ligne = ligne.strip()
        if not ligne or ligne.startswith("SEAS") or ligne.startswith("#"):
            continue
        parties = ligne.split()
        if len(parties) < 4:
            continue
        try:
            saison = parties[0]
            annee  = int(parties[1])
            anomalie = float(parties[3])  # colonne ANOM

            mois = SAISON_VERS_MOIS.get(saison)
            if mois is None:
                continue

            # Ajustement d'année pour NDJ (novembre-décembre-janvier)
            if saison == "NDJ":
                annee_date = annee
            else:
                annee_date = annee

            date = pd.Timestamp(year=annee_date, month=mois, day=1)
            lignes.append({"Date": date, "ONI": anomalie, "Saison": saison})
        except (ValueError, IndexError):
            continue

    df = pd.DataFrame(lignes)
    return df.sort_values("Date").drop_duplicates(subset="Date").reset_index(drop=True)


def telecharger_oni(url: str, nb_tentatives: int = 3) -> str:
    """Télécharge le contenu brut d'une URL NOAA."""
    import time
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; Python-requests; scientific-research)"
    }
    for tentative in range(1, nb_tentatives + 1):
        try:
            print(f"[INFO] Tentative {tentative} — {url[:70]}...")
            reponse = requests.get(url, timeout=30, headers=headers)
            reponse.raise_for_status()
            print(f"[OK] Téléchargement réussi ({len(reponse.text)} caractères)")
            return reponse.text
        except requests.exceptions.RequestException as e:
            print(f"[AVERTISSEMENT] Tentative {tentative} échouée : {e}")
            if tentative < nb_tentatives:
                time.sleep(5 * tentative)

    raise RuntimeError(f"Impossible de télécharger depuis {url} après {nb_tentatives} tentatives.")


def filtrer_periode(df: pd.DataFrame, annee_debut: int, annee_fin: int) -> pd.DataFrame:
    """Filtre le DataFrame sur la période souhaitée."""
    masque = (df["Date"].dt.year >= annee_debut) & (df["Date"].dt.year <= annee_fin)
    return df[masque].reset_index(drop=True)


def classifier_enso(oni: float) -> str:
    """Retourne la phase ENSO selon le seuil standard NOAA (±0.5°C)."""
    if oni >= SEUIL_EL_NINO:
        return "El Niño"
    elif oni <= SEUIL_LA_NINA:
        return "La Niña"
    else:
        return "Neutre"


def enrichir_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute des colonnes utiles pour la modélisation."""
    df = df.copy()

    # Phase ENSO
    df["Phase_ENSO"] = df["ONI"].apply(classifier_enso)

    # ONI décalé de 1, 2, 3, 6 mois (lags pour modèles)
    for lag in [1, 2, 3, 6]:
        df[f"ONI_lag{lag}m"] = df["ONI"].shift(lag)

    # Moyenne glissante sur 3 mois (lissage)
    df["ONI_MA3"] = df["ONI"].rolling(window=3, center=True).mean()

    return df


def sauvegarder(df: pd.DataFrame, chemin: str) -> None:
    # On sauvegarde toutes les colonnes sauf les lags (pour le fichier de base)
    cols_base = ["Date", "ONI", "Saison", "Phase_ENSO"]
    df[cols_base].to_csv(chemin, index=False, date_format="%Y-%m-%d", float_format="%.2f")
    print(f"[SAUVEGARDE] {chemin} ({len(df)} lignes)")

    # Fichier enrichi séparé (avec lags)
    chemin_enrichi = chemin.replace(".csv", "_enrichi.csv")
    df.to_csv(chemin_enrichi, index=False, date_format="%Y-%m-%d", float_format="%.2f")
    print(f"[SAUVEGARDE] {chemin_enrichi} ({len(df)} lignes, avec lags)")


def main():
    print("=" * 60)
    print(" RÉCUPÉRATION INDICE ENSO/ONI (NOAA) — 1999–2025")
    print("=" * 60)

    # Tentative 1 : oni.ascii.txt
    try:
        texte_brut = telecharger_oni(URLS_NOAA["oni_ascii"])
        df = parser_oni_ascii(texte_brut)
        print(f"[INFO] {len(df)} entrées parsées (toutes années confondues)")
    except Exception as e:
        print(f"[ERREUR] Source principale échouée : {e}")
        print("[INFO] Tentative avec source alternative SSTOI...")
        try:
            texte_brut = telecharger_oni(URLS_NOAA["oni_ersst"])
            # Le fichier sstoi a un format différent : YR MON SST SSTA ...
            df = pd.read_csv(
                io.StringIO(texte_brut), delim_whitespace=True,
                names=["Annee", "Mois", "SST", "SSTA", "SST_Nino12", "SSTA_Nino12",
                       "SST_Nino3", "SSTA_Nino3", "SST_Nino4", "SSTA_Nino4"],
                comment="#"
            )
            df["Date"] = pd.to_datetime(
                df["Annee"].astype(str) + "-" + df["Mois"].astype(str) + "-01"
            )
            df.rename(columns={"SSTA": "ONI"}, inplace=True)  # Nino3.4 anomaly ≈ ONI
            df["Saison"] = "NA"
            df = df[["Date", "ONI", "Saison"]].sort_values("Date")
        except Exception as e2:
            raise RuntimeError(
                f"Toutes les sources ont échoué.\n"
                f"  Source 1 : {e}\n"
                f"  Source 2 : {e2}\n"
                "Téléchargez manuellement depuis :\n"
                "  https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
            )

    # Filtrage sur la période 1999–2025
    df_filtre = filtrer_periode(df, DATE_DEBUT, DATE_FIN)
    print(
        f"[INFO] Après filtrage {DATE_DEBUT}–{DATE_FIN} : "
        f"{len(df_filtre)} lignes "
        f"({df_filtre['Date'].min().date()} → {df_filtre['Date'].max().date()})"
    )

    # Enrichissement
    df_enrichi = enrichir_dataframe(df_filtre)

    # Statistiques
    print("\n[STATS] Distribution de l'ONI :")
    print(df_enrichi["ONI"].describe().round(3))
    print("\n[STATS] Répartition des phases ENSO :")
    print(df_enrichi["Phase_ENSO"].value_counts())

    # Sauvegarde
    sauvegarder(df_enrichi, FICHIER_SORTIE)

    # Vérification de couverture
    if df_filtre["Date"].min().year > DATE_DEBUT:
        print(
            f"[AVERTISSEMENT] Données disponibles à partir de "
            f"{df_filtre['Date'].min().year} seulement."
        )

    return df_enrichi


if __name__ == "__main__":
    df_enso = main()
