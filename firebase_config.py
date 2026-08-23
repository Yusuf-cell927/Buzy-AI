"""
firebase_config.py
-------------------
Initialises Firebase Admin SDK using the service-account key file.

The developer must replace firebase-key.json with their own Firebase
service-account JSON before running the application.

This module also provides get_all_knowledge(), which dynamically reads
every collection and document from Firestore and returns the data as a
structured text block — no hardcoded collection names needed.
"""

import os
import json
import logging

import firebase_admin
from firebase_admin import credentials, firestore

logger = logging.getLogger(__name__)

# ── Initialise Firebase ───────────────────────────────────────────────────────

KEY_FILE = os.path.join(os.path.dirname(__file__), "firebase-key.json")

_db = None  # Firestore client — initialised once on first use


def _init_firebase():
    """Initialise Firebase Admin SDK (idempotent — safe to call many times)."""
    global _db
    if _db is not None:
        return _db

    if not firebase_admin._apps:
        try:
            cred = credentials.Certificate(KEY_FILE)
            firebase_admin.initialize_app(cred)
            logger.info("Firebase initialised successfully.")
        except Exception as e:
            logger.error(f"Firebase init failed: {e}")
            raise RuntimeError(
                f"Could not initialise Firebase. "
                f"Make sure firebase-key.json is a valid service-account file. "
                f"Error: {e}"
            )

    _db = firestore.client()
    return _db


# ── Knowledge retrieval ───────────────────────────────────────────────────────

def get_all_knowledge() -> str:
    """
    Dynamically fetch every collection → document → field from Firestore
    and return it as a formatted text block for the LLM.

    No collection names are hardcoded. The developer manages the database
    structure independently — this function reads whatever is there.

    Returns an empty string (not an error) if Firestore is empty or
    unreachable, so the chatbot can still respond using Gemini's own
    knowledge.
    """
    try:
        db = _init_firebase()
    except RuntimeError as e:
        logger.warning(f"Firebase unavailable: {e}")
        return ""

    sections = []

    try:
        collections = db.collections()
        for collection in collections:
            col_name = collection.id
            docs = collection.stream()
            col_lines = [f"[Collection: {col_name}]"]

            for doc in docs:
                data = doc.to_dict()
                if not data:
                    continue
                col_lines.append(f"  Document: {doc.id}")
                for field, value in data.items():
                    # Handle nested dicts (sub-documents / maps)
                    if isinstance(value, dict):
                        col_lines.append(f"    {field}:")
                        for sub_key, sub_val in value.items():
                            col_lines.append(f"      {sub_key}: {sub_val}")
                    elif isinstance(value, list):
                        col_lines.append(
                            f"    {field}: {', '.join(str(v) for v in value)}"
                        )
                    else:
                        col_lines.append(f"    {field}: {value}")

            sections.append("\n".join(col_lines))

    except Exception as e:
        logger.error(f"Error reading Firestore: {e}")
        return ""

    return "\n\n".join(sections)


def get_relevant_knowledge(query: str) -> str:
    """
    Return all knowledge from Firestore. In a production system you would
    filter by relevance to `query` here (e.g. vector search). For this
    educational project, all data is returned and the LLM selects what is
    relevant — which is correct and sufficient for moderate-sized databases.
    """
    return get_all_knowledge()
