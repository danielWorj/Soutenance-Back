"""
data_api.py
Blueprint Flask pour l'import des données (prix + précipitations).
Toutes les réponses sont en JSON avec { statut, message, data }.
"""

from flask import Blueprint, request, jsonify

from services.data_provider import (
    fetch_enso_oni,
    fetch_toutes_precipitations,
    fetch_precipitations,
    fetch_prix_cacao,
    get_historique_imports,
    get_donnees_modelisation,
)

data_bp = Blueprint("data", __name__, url_prefix="/api/data")


def reponse(statut: bool, message: str, data: dict = None):
    return jsonify({"statut": statut, "message": message, "data": data or {}})


# ─────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────

@data_bp.route("/import/precipitations", methods=["POST"])
def importer_precipitations():
    """Importe les précipitations depuis Open-Meteo pour un ou tous les pays."""
    date_debut = request.args.get("date_debut")
    date_fin   = request.args.get("date_fin")
    pays       = request.args.get("pays")

    if not date_debut or not date_fin:
        return reponse(False, "Paramètres date_debut et date_fin requis")

    if pays:
        ok, msg, nb = fetch_precipitations(pays, date_debut, date_fin)
    else:
        ok, msg, nb = fetch_toutes_precipitations(date_debut, date_fin)

    return reponse(ok, msg, {"nb_lignes": nb})


@data_bp.route("/import/prix", methods=["POST"])
def importer_prix():
    """Importe les prix du cacao depuis FAO/GIEWS."""
    date_debut = request.args.get("date_debut")
    date_fin   = request.args.get("date_fin")

    if not date_debut or not date_fin:
        return reponse(False, "Paramètres date_debut et date_fin requis")

    ok, msg, nb = fetch_prix_cacao(date_debut, date_fin)
    return reponse(ok, msg, {"nb_lignes": nb})


@data_bp.route("/import/tout", methods=["POST"])
def importer_tout():
    """Import complet : prix + précipitations des 3 pays en une seule opération."""
    date_debut = request.args.get("date_debut")
    date_fin   = request.args.get("date_fin")

    if not date_debut or not date_fin:
        return reponse(False, "Paramètres date_debut et date_fin requis")

    resultats = {}

    ok_prix, msg_prix, nb_prix = fetch_prix_cacao(date_debut, date_fin)
    resultats["prix"] = {"statut": ok_prix, "message": msg_prix, "nb_lignes": nb_prix}

    ok_p, msg_p, nb_p = fetch_toutes_precipitations(date_debut, date_fin)
    resultats["precipitations"] = {"statut": ok_p, "message": msg_p, "nb_lignes": nb_p}

    succes_global = ok_prix and ok_p
    msg_global = "Import complet réussi" if succes_global else "Import partiel ou échoué"

    return reponse(succes_global, msg_global, resultats)


@data_bp.route("/historique-imports", methods=["GET"])
def historique_imports():
    """Retourne les 50 derniers logs d'import."""
    logs = get_historique_imports()
    return reponse(True, f"{len(logs)} logs trouvés", {"logs": logs})


@data_bp.route("/apercu", methods=["GET"])
def apercu_donnees():
    """Retourne un aperçu des données disponibles pour la modélisation."""
    date_debut = request.args.get("date_debut")
    date_fin   = request.args.get("date_fin")
    limit      = int(request.args.get("limit", 10))
    limit      = max(1, min(limit, 100))

    try:
        df = get_donnees_modelisation(date_debut, date_fin)
        total = len(df)
        df_apercu = df.tail(limit).reset_index()
        df_apercu["date"] = df_apercu["date"].astype(str)

        return reponse(True, f"{total} mois disponibles", {
            "total_mois": total,
            "date_debut": str(df.index[0].date()) if total > 0 else None,
            "date_fin":   str(df.index[-1].date()) if total > 0 else None,
            "apercu":     df_apercu.to_dict(orient="records"),
        })
    except Exception as e:
        return reponse(False, f"Erreur : {e}")


@data_bp.route("/import/enso", methods=["POST"])
def importer_enso():
    """Importe l'indice ENSO/ONI mensuel depuis NOAA CPC."""
    date_debut = request.args.get("date_debut")
    date_fin   = request.args.get("date_fin")
    ok, msg, nb = fetch_enso_oni(date_debut, date_fin)
    return reponse(ok, msg, {"nb_lignes": nb})