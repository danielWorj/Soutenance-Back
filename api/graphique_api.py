"""
graphique_api.py
Blueprint Flask pour la génération des graphiques.
Chaque endpoint retourne une image PNG directement.
"""

from flask import Blueprint, request, Response

from services.graphique_generator import (
    graphique_prix,
    graphique_precipitations,
    graphique_combine,
    graphique_prevision,
)

graphique_bp = Blueprint("graphique", __name__, url_prefix="/api/graphique")

PNG = "image/png"


# ─────────────────────────────────────────────
# Endpoints — retournent une image PNG
# ─────────────────────────────────────────────

@graphique_bp.route("/prix", methods=["GET"])
def get_graphique_prix():
    """Retourne une image PNG de la courbe des prix du cacao sur la période."""
    date_debut  = request.args.get("date_debut")
    date_fin    = request.args.get("date_fin")
    granularite = request.args.get("granularite", "mensuel")

    if not date_debut or not date_fin:
        return Response("Paramètres date_debut et date_fin requis", status=400)

    image_bytes = graphique_prix(date_debut, date_fin, granularite)
    return Response(image_bytes, mimetype=PNG)


@graphique_bp.route("/precipitations", methods=["GET"])
def get_graphique_precipitations():
    """
    Retourne une image PNG des précipitations par pays sur la période.
    Le paramètre `pays` accepte plusieurs valeurs séparées par des virgules.
    """
    date_debut  = request.args.get("date_debut")
    date_fin    = request.args.get("date_fin")
    pays        = request.args.get("pays")
    granularite = request.args.get("granularite", "mensuel")

    if not date_debut or not date_fin:
        return Response("Paramètres date_debut et date_fin requis", status=400)

    pays_liste = [p.strip() for p in pays.split(",")] if pays else None
    image_bytes = graphique_precipitations(date_debut, date_fin, pays_liste, granularite)
    return Response(image_bytes, mimetype=PNG)


@graphique_bp.route("/combine", methods=["GET"])
def get_graphique_combine():
    """Retourne un graphique double axe : prix cacao (gauche) + précipitations d'un pays (droite)."""
    date_debut  = request.args.get("date_debut")
    date_fin    = request.args.get("date_fin")
    pays_precip = request.args.get("pays_precip", "cote_ivoire")
    granularite = request.args.get("granularite", "mensuel")

    if not date_debut or not date_fin:
        return Response("Paramètres date_debut et date_fin requis", status=400)

    image_bytes = graphique_combine(date_debut, date_fin, pays_precip, granularite)
    return Response(image_bytes, mimetype=PNG)


@graphique_bp.route("/prevision", methods=["GET"])
def get_graphique_prevision():
    """Retourne un graphique avec l'historique + prévisions + intervalle de confiance."""
    nb_mois    = int(request.args.get("nb_mois_historique", 24))
    modele_id  = request.args.get("modele_id", type=int)

    image_bytes = graphique_prevision(nb_mois, modele_id)
    return Response(image_bytes, mimetype=PNG)