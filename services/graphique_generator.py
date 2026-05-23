"""
graphique_generator.py
Génère les graphiques à partir des données en BDD et retourne l'image en bytes.
"""

import io
import pandas as pd
import matplotlib
matplotlib.use("Agg")  # Backend non-interactif (serveur)
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from typing import Optional, List

from services.db_config import get_db


# Style global
plt.rcParams.update({
    "figure.facecolor": "#FAFAFA",
    "axes.facecolor":   "#FFFFFF",
    "axes.grid":        True,
    "grid.alpha":       0.3,
    "font.family":      "DejaVu Sans",
    "font.size":        10,
})

COULEURS = {
    "prix":          "#2E86AB",
    "cote_ivoire":   "#A23B72",
    "ghana":         "#F18F01",
    "cameroun":      "#C73E1D",
    "prevision":     "#3BB273",
    "ic":            "#3BB273",
}


# ─────────────────────────────────────────────
# Récupération des données depuis BDD
# ─────────────────────────────────────────────

def _get_prix(date_debut: str, date_fin: str) -> pd.DataFrame:
    with get_db() as conn:
        df = pd.read_sql(
            """
            SELECT date, prix_usd FROM prix_cacao
            WHERE date BETWEEN ? AND ?
            ORDER BY date
            """,
            conn, params=(date_debut, date_fin),
        )
    df["date"] = pd.to_datetime(df["date"])
    return df


def _get_precipitations(date_debut: str, date_fin: str, pays: List[str] = None) -> pd.DataFrame:
    pays_liste = pays or ["cote_ivoire", "ghana", "cameroun"]
    placeholders = ",".join(["?" for _ in pays_liste])
    with get_db() as conn:
        df = pd.read_sql(
            f"""
            SELECT date, pays, precip_mm FROM precipitations
            WHERE date BETWEEN ? AND ?
            AND pays IN ({placeholders})
            ORDER BY date
            """,
            conn,
            params=(date_debut, date_fin, *pays_liste),
        )
    df["date"] = pd.to_datetime(df["date"])
    return df


def _get_previsions_recentes(modele_id: int = None) -> pd.DataFrame:
    with get_db() as conn:
        query = "SELECT date_prev, prix_prevu, ic_bas, ic_haut, signal FROM previsions"
        if modele_id:
            query += f" WHERE modele_id = {modele_id}"
        query += " ORDER BY date_prev"
        df = pd.read_sql(query, conn)
    if not df.empty:
        df["date_prev"] = pd.to_datetime(df["date_prev"])
    return df


def _sauvegarder_image(fig) -> bytes:
    """Convertit la figure matplotlib en bytes PNG."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    buf.seek(0)
    plt.close(fig)
    return buf.read()


# ─────────────────────────────────────────────
# 1. Graphique des prix
# ─────────────────────────────────────────────

def graphique_prix(
    date_debut: str,
    date_fin: str,
    granularite: str = "mensuel",
) -> bytes:
    """
    Courbe des prix du cacao sur une période.

    Args:
        date_debut  : 'YYYY-MM-DD'
        date_fin    : 'YYYY-MM-DD'
        granularite : 'journalier' | 'mensuel' | 'trimestriel' | 'annuel'

    Returns:
        bytes PNG
    """
    df = _get_prix(date_debut, date_fin)
    if df.empty:
        return _image_vide("Aucune donnée de prix disponible sur cette période")

    df = df.set_index("date")
    if granularite == "mensuel":
        df = df.resample("MS").mean()
    elif granularite == "trimestriel":
        df = df.resample("QS").mean()
    elif granularite == "annuel":
        df = df.resample("YS").mean()

    fig, ax = plt.subplots(figsize=(12, 5))
    ax.plot(df.index, df["prix_usd"], color=COULEURS["prix"], linewidth=2, label="Prix cacao")
    ax.fill_between(df.index, df["prix_usd"], alpha=0.1, color=COULEURS["prix"])

    ax.set_title(f"Prix du cacao (USD/tonne) — {date_debut} à {date_fin}", fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("Prix (USD/tonne)")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    fig.autofmt_xdate()
    ax.legend()

    return _sauvegarder_image(fig)


# ─────────────────────────────────────────────
# 2. Graphique des précipitations
# ─────────────────────────────────────────────

def graphique_precipitations(
    date_debut: str,
    date_fin: str,
    pays: List[str] = None,
    granularite: str = "mensuel",
) -> bytes:
    """Courbe des précipitations par pays sur une période."""
    df = _get_precipitations(date_debut, date_fin, pays)
    if df.empty:
        return _image_vide("Aucune donnée de précipitation disponible")

    fig, ax = plt.subplots(figsize=(12, 5))

    for p in df["pays"].unique():
        df_pays = df[df["pays"] == p].set_index("date").resample(
            {"mensuel": "MS", "trimestriel": "QS", "annuel": "YS"}.get(granularite, "MS")
        ).sum()
        label = p.replace("_", " ").title()
        ax.plot(df_pays.index, df_pays["precip_mm"],
                color=COULEURS.get(p, "#555"), linewidth=2, label=label)

    ax.set_title(f"Précipitations mensuelles (mm) — {date_debut} à {date_fin}",
                 fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("Précipitations (mm)")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    fig.autofmt_xdate()
    ax.legend()

    return _sauvegarder_image(fig)


# ─────────────────────────────────────────────
# 3. Graphique combiné (prix + précipitations)
# ─────────────────────────────────────────────

def graphique_combine(
    date_debut: str,
    date_fin: str,
    pays_precip: str = "cote_ivoire",
    granularite: str = "mensuel",
) -> bytes:
    """
    Double axe : prix (gauche) + précipitations d'un pays (droite).
    """
    df_prix   = _get_prix(date_debut, date_fin).set_index("date")
    df_precip = _get_precipitations(date_debut, date_fin, [pays_precip])

    if df_prix.empty or df_precip.empty:
        return _image_vide("Données insuffisantes pour le graphe combiné")

    freq = {"mensuel": "MS", "trimestriel": "QS", "annuel": "YS"}.get(granularite, "MS")
    df_prix   = df_prix.resample(freq).mean()
    df_precip = df_precip[df_precip["pays"] == pays_precip].set_index("date").resample(freq).sum()

    fig, ax1 = plt.subplots(figsize=(13, 5))
    ax2 = ax1.twinx()

    ax1.plot(df_prix.index, df_prix["prix_usd"],
             color=COULEURS["prix"], linewidth=2.5, label="Prix cacao")
    ax2.bar(df_precip.index, df_precip["precip_mm"],
            color=COULEURS.get(pays_precip, "#555"), alpha=0.4, width=20,
            label=f"Précip. {pays_precip.replace('_',' ').title()}")

    ax1.set_ylabel("Prix (USD/tonne)", color=COULEURS["prix"])
    ax2.set_ylabel("Précipitations (mm)", color=COULEURS.get(pays_precip, "#555"))
    ax1.set_xlabel("Date")
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    fig.autofmt_xdate()

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper left")
    ax1.set_title(f"Prix cacao vs Précipitations ({pays_precip.replace('_',' ').title()})",
                  fontsize=13, fontweight="bold")

    return _sauvegarder_image(fig)


# ─────────────────────────────────────────────
# 4. Graphique prévision (historique + forecast)
# ─────────────────────────────────────────────

def graphique_prevision(
    nb_mois_historique: int = 24,
    modele_id: int = None,
) -> bytes:
    """
    Affiche les N derniers mois d'historique + les prévisions avec IC.
    """
    df_prev = _get_previsions_recentes(modele_id)
    if df_prev.empty:
        return _image_vide("Aucune prévision disponible. Lancez d'abord une prévision.")

    # Historique récent
    date_fin_hist = df_prev["date_prev"].min() - pd.offsets.MonthBegin(1)
    date_deb_hist = date_fin_hist - pd.DateOffset(months=nb_mois_historique)
    df_hist = _get_prix(
        str(date_deb_hist.date()),
        str(date_fin_hist.date()),
    ).set_index("date").resample("MS").mean()

    fig, ax = plt.subplots(figsize=(13, 5))

    # Historique
    ax.plot(df_hist.index, df_hist["prix_usd"],
            color=COULEURS["prix"], linewidth=2, label="Historique")

    # Prévisions
    ax.plot(df_prev["date_prev"], df_prev["prix_prevu"],
            color=COULEURS["prevision"], linewidth=2.5,
            linestyle="--", marker="o", markersize=5, label="Prévision")

    # Intervalle de confiance 95%
    ax.fill_between(
        df_prev["date_prev"],
        df_prev["ic_bas"],
        df_prev["ic_haut"],
        color=COULEURS["ic"], alpha=0.15, label="IC 95%",
    )

    # Ligne de séparation
    if not df_hist.empty:
        ax.axvline(df_hist.index[-1], color="gray", linestyle=":", linewidth=1.5)

    ax.set_title("Prévision des prix du cacao (USD/tonne)", fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("Prix (USD/tonne)")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    fig.autofmt_xdate()
    ax.legend()

    return _sauvegarder_image(fig)


# ─────────────────────────────────────────────
# 5. Image vide (fallback)
# ─────────────────────────────────────────────

def _image_vide(message: str) -> bytes:
    """Retourne une image PNG avec un message d'erreur."""
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.text(0.5, 0.5, message, ha="center", va="center",
            fontsize=12, color="#888", transform=ax.transAxes)
    ax.axis("off")
    return _sauvegarder_image(fig)