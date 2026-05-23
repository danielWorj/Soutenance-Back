"""
db_config.py
Connexion et gestion de la base de données SQLite.
Crée les tables si elles n'existent pas.
"""

import sqlite3
import os
from contextlib import contextmanager

# Chemin absolu vers la base de données
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "cacao_forecast.db")


def get_connection() -> sqlite3.Connection:
    """Retourne une connexion SQLite avec support des colonnes par nom."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_db():
    """Context manager pour utiliser la BDD avec fermeture automatique."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Initialise toutes les tables de la base de données."""
    with get_db() as conn:
        conn.executescript("""
            -- Table des prix journaliers du cacao
            CREATE TABLE IF NOT EXISTS prix_cacao (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT    NOT NULL UNIQUE,
                prix_usd    REAL    NOT NULL,
                source      TEXT    DEFAULT 'API',
                created_at  TEXT    DEFAULT (datetime('now'))
            );

            -- Table des précipitations journalières
            CREATE TABLE IF NOT EXISTS precipitations (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT    NOT NULL,
                pays        TEXT    NOT NULL CHECK(pays IN ('cote_ivoire','ghana','cameroun')),
                precip_mm   REAL    NOT NULL,
                source      TEXT    DEFAULT 'API',
                created_at  TEXT    DEFAULT (datetime('now')),
                UNIQUE(date, pays)
            );

            -- Table de l'indice ENSO/ONI
            CREATE TABLE IF NOT EXISTS indice_enso (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT    NOT NULL UNIQUE,
                oni         REAL,
                saison      TEXT,
                phase_enso  TEXT,
                created_at  TEXT    DEFAULT (datetime('now'))
            );

            -- Table des modèles SARIMAX entraînés
            CREATE TABLE IF NOT EXISTS modeles (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                nom            TEXT    NOT NULL,
                ordre_p        INTEGER,
                ordre_d        INTEGER,
                ordre_q        INTEGER,
                ordre_sp       INTEGER,
                ordre_sd       INTEGER,
                ordre_sq       INTEGER,
                saisonnalite   INTEGER,
                aic            REAL,
                bic            REAL,
                mae            REAL,
                rmse           REAL,
                mape           REAL,
                date_debut     TEXT,
                date_fin       TEXT,
                fichier_modele TEXT,
                actif          INTEGER DEFAULT 0,
                created_at     TEXT    DEFAULT (datetime('now'))
            );

            -- Table des prévisions générées
            CREATE TABLE IF NOT EXISTS previsions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                modele_id   INTEGER REFERENCES modeles(id),
                date_prev   TEXT    NOT NULL,
                horizon_m   INTEGER NOT NULL,
                prix_prevu  REAL    NOT NULL,
                ic_bas      REAL,
                ic_haut     REAL,
                signal      TEXT    CHECK(signal IN ('vert','orange','rouge')),
                created_at  TEXT    DEFAULT (datetime('now'))
            );

            -- Table des logs d'import
            CREATE TABLE IF NOT EXISTS logs_import (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                source      TEXT    NOT NULL,
                type_data   TEXT    NOT NULL,
                statut      TEXT    NOT NULL CHECK(statut IN ('succes','echec')),
                message     TEXT,
                nb_lignes   INTEGER DEFAULT 0,
                created_at  TEXT    DEFAULT (datetime('now'))
            );
        """)
    print(f"[DB] Base initialisée : {DB_PATH}")


if __name__ == "__main__":
    init_db()