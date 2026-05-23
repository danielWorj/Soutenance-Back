"""
expert_api.py
Blueprint Flask pour l'administration du système expert SARIMAX.
"""

from flask import Blueprint, request, jsonify

from services.syst_expert import (
    entrainer_modele,
    get_historique_modeles,
    get_statut_systeme,
    charger_modele_actif,
)
from services.db_config import get_db

expert_bp = Blueprint("expert", __name__, url_prefix="/api/expert")


def reponse(statut: bool, message: str, data: dict = None):
    return jsonify({"statut": statut, "message": message, "data": data or {}})


# ─────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────

@expert_bp.route("/entrainer", methods=["POST"])
def lancer_entrainement():
    """
    Lance le cycle complet du système expert :
    diagnostic → sélection ordres AIC → entraînement SARIMAX → validation → sauvegarde.
    """
    date_debut   = request.args.get("date_debut")
    date_fin     = request.args.get("date_fin")
    saisonnalite = int(request.args.get("saisonnalite", 12))

    rapport = entrainer_modele(date_debut, date_fin, saisonnalite)

    return reponse(
        rapport["statut"],
        rapport["message"],
        {
            "modele_id":  rapport.get("modele_id"),
            "parametres": rapport.get("parametres", {}),
            "metriques":  rapport.get("metriques", {}),
            "diagnostic": rapport.get("diagnostic", {}),
        },
    )


@expert_bp.route("/statut", methods=["GET"])
def statut_systeme():
    """Retourne l'état global du système expert."""
    statut = get_statut_systeme()
    pret   = statut["pret_pour_entrainement"]
    msg    = "Système prêt" if pret else "Données insuffisantes pour entraîner le modèle"
    return reponse(True, msg, statut)


@expert_bp.route("/modele-actif", methods=["GET"])
def modele_actif():
    """Retourne les informations du modèle SARIMAX actuellement actif."""
    modele = charger_modele_actif()
    if not modele:
        return reponse(False, "Aucun modèle actif trouvé")

    # Exclure l'objet fit (non sérialisable JSON)
    info = {k: v for k, v in modele.items() if k not in ("fit",)}
    return reponse(True, "Modèle actif trouvé", info)


@expert_bp.route("/historique-modeles", methods=["GET"])
def historique_modeles():
    """Retourne la liste de tous les modèles entraînés."""
    modeles = get_historique_modeles()
    return reponse(True, f"{len(modeles)} modèle(s) trouvé(s)", {"modeles": modeles})


@expert_bp.route("/activer/<int:modele_id>", methods=["PUT"])
def activer_modele(modele_id: int):
    """Active un modèle spécifique par son ID (désactive les autres)."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT id, nom, fichier_modele FROM modeles WHERE id = ?", (modele_id,)
            ).fetchone()

            if not row:
                return reponse(False, f"Modèle ID {modele_id} introuvable")

            import os
            if not os.path.exists(row["fichier_modele"]):
                return reponse(False, "Fichier modèle introuvable sur le disque")

            conn.execute("UPDATE modeles SET actif = 0")
            conn.execute("UPDATE modeles SET actif = 1 WHERE id = ?", (modele_id,))

        return reponse(True, f"Modèle '{row['nom']}' activé avec succès", {"modele_id": modele_id})

    except Exception as e:
        return reponse(False, f"Erreur activation modèle : {e}")


@expert_bp.route("/modele/<int:modele_id>", methods=["DELETE"])
def supprimer_modele(modele_id: int):
    """Supprime un modèle de la BDD et son fichier pickle. Le modèle actif ne peut pas être supprimé."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT actif, fichier_modele, nom FROM modeles WHERE id = ?", (modele_id,)
            ).fetchone()

            if not row:
                return reponse(False, "Modèle introuvable")

            if row["actif"] == 1:
                return reponse(False, "Impossible de supprimer le modèle actif. Activez un autre modèle d'abord.")

            import os
            if os.path.exists(row["fichier_modele"]):
                os.remove(row["fichier_modele"])

            conn.execute("DELETE FROM modeles WHERE id = ?", (modele_id,))

        return reponse(True, f"Modèle '{row['nom']}' supprimé", {"modele_id": modele_id})

    except Exception as e:
        return reponse(False, f"Erreur suppression : {e}")