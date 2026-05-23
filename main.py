"""
main.py
Point d'entrée Flask de l'application CacaoForecast.
Initialise la BDD et enregistre tous les Blueprints.
"""

from flask import Flask, jsonify
from flask_cors import CORS

from services.db_config import init_db
from api.data_api      import data_bp
from api.expert_api    import expert_bp
from api.prevision_api import prevision_bp
from api.graphique_api import graphique_bp

# ─────────────────────────────────────────────
# Création de l'application
# ─────────────────────────────────────────────

app = Flask(__name__)
CORS(app)  # En prod : restreindre aux origines du frontend

# ─────────────────────────────────────────────
# Enregistrement des Blueprints
# ─────────────────────────────────────────────

app.register_blueprint(data_bp)
app.register_blueprint(expert_bp)
app.register_blueprint(prevision_bp)
app.register_blueprint(graphique_bp)

# ─────────────────────────────────────────────
# Initialisation de la BDD
# ─────────────────────────────────────────────

with app.app_context():
    init_db()

# ─────────────────────────────────────────────
# Routes utilitaires
# ─────────────────────────────────────────────

@app.route("/", methods=["GET"])
def root():
    return jsonify({
        "app":     "CacaoForecast API",
        "version": "1.0.0",
        "statut":  "en ligne",
        "routes": {
            "import_données": "/api/data",
            "système_expert": "/api/expert",
            "prévisions":     "/api/prevision",
            "graphiques":     "/api/graphique",
        },
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"statut": "ok"})


# ─────────────────────────────────────────────
# Lancement
# ─────────────────────────────────────────────

if __name__ == "__main__":
    print("✅ CacaoForecast API démarrée")
    print("🌐 http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, debug=True)