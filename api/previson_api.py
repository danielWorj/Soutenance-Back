"""
prevision_api.py
Blueprint Flask pour la génération et consultation des prévisions de prix.
"""

from flask import Blueprint, request, jsonify

from services.prevision import (
    generer_prevision,
    get_historique_previsions,
    get_prevision_par_id,
    configurer_seuils,
    SEUIL_BAS,
    SEUIL_HAUT,
)

prevision_bp = Blueprint("prevision", __name__, url_prefix="/api/prevision")


def reponse(statut: bool, message: str, data: dict = None):
    return jsonify({"statut": statut, "message": message, "data": data or {}})


# ─────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────

@prevision_bp.route("/generer", methods=["POST"])
def lancer_prevision():
    """
    Génère une prévision de prix sur N mois à partir du modèle SARIMAX actif.
    Retourne les prix prévus mois par mois avec intervalles de confiance et signaux d'alerte.
    """
    horizon    = int(request.args.get("horizon", 6))
    seuil_bas  = request.args.get("seuil_bas",  type=float)
    seuil_haut = request.args.get("seuil_haut", type=float)

    if horizon < 1 or horizon > 24:
        return reponse(False, "L'horizon doit être compris entre 1 et 24 mois")

    kwargs = {"horizon_mois": horizon}
    if seuil_bas  is not None: kwargs["seuil_bas"]  = seuil_bas
    if seuil_haut is not None: kwargs["seuil_haut"] = seuil_haut

    resultat = generer_prevision(**kwargs)

    return reponse(
        resultat["statut"],
        resultat["message"],
        {
            "horizon":    resultat["horizon"],
            "previsions": resultat["previsions"],
            "resume":     resultat["resume"],
        },
    )


@prevision_bp.route("/historique", methods=["GET"])
def historique_previsions():
    """Retourne l'historique des prévisions générées."""
    limit = int(request.args.get("limit", 100))
    limit = max(1, min(limit, 500))
    previsions = get_historique_previsions(limit)
    return reponse(True, f"{len(previsions)} prévision(s) trouvée(s)", {"previsions": previsions})


@prevision_bp.route("/<int:prevision_id>", methods=["GET"])
def detail_prevision(prevision_id: int):
    """Retourne le détail d'une prévision par son ID."""
    prev = get_prevision_par_id(prevision_id)
    if not prev:
        return reponse(False, f"Prévision ID {prevision_id} introuvable")
    return reponse(True, "Prévision trouvée", prev)


@prevision_bp.route("/seuils", methods=["PUT"])
def mettre_a_jour_seuils():
    """Met à jour les seuils d'alerte pour les signaux vert/orange/rouge."""
    body = request.get_json()
    if not body or "seuil_bas" not in body or "seuil_haut" not in body:
        return reponse(False, "Corps JSON requis avec seuil_bas et seuil_haut")

    resultat = configurer_seuils(float(body["seuil_bas"]), float(body["seuil_haut"]))
    return reponse(resultat["statut"], resultat["message"], resultat)


@prevision_bp.route("/seuils/actuels", methods=["GET"])
def seuils_actuels():
    """Retourne les seuils d'alerte actuellement configurés."""
    return reponse(True, "Seuils actuels", {
        "seuil_bas":  SEUIL_BAS,
        "seuil_haut": SEUIL_HAUT,
        "description": {
            "vert":   f"Prix entre {SEUIL_BAS} et {SEUIL_HAUT} USD/tonne",
            "orange": "Prix à ±10% des seuils",
            "rouge":  f"Prix < {SEUIL_BAS} ou > {SEUIL_HAUT} USD/tonne",
        },
    })