"""
app.py
------
Flask application for Buzy AI chatbot.

Routes:
  GET  /           → serves templates/index.html
  POST /api/chat   → processes chatbot requests, returns JSON

The backend:
  1. Validates the request.
  2. Retrieves relevant knowledge from Firebase Firestore.
  3. Builds a context-rich prompt combining Firebase data +
     conversation history + the user's message.
  4. Sends the prompt to Gemini via the Google GenAI SDK.
  5. Returns the reply as JSON.

No API keys, Firebase credentials, or internal instructions are ever
sent to the frontend.
"""

import os
import logging

from flask import Flask, request, jsonify, render_template
from google import genai
from google.genai import types

from chatbot_config import SYSTEM_PROMPT, CHATBOT_TITLE
from firebase_config import get_relevant_knowledge

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Flask app ─────────────────────────────────────────────────────────────────

app = Flask(__name__)

# ── Gemini client ─────────────────────────────────────────────────────────────

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

if not GEMINI_API_KEY:
    logger.warning(
        "GEMINI_API_KEY environment variable is not set. "
        "The chatbot will not be able to generate responses."
    )

gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# Use the latest generally available Gemini model.
# Update this string when a newer stable model is released.
GEMINI_MODEL = "gemini-3.6-flash"

# Maximum number of previous conversation turns kept in memory.
MAX_HISTORY_TURNS = 10


# ── Helper functions ──────────────────────────────────────────────────────────

def build_prompt(user_message: str, history: list, firebase_data: str) -> str:
    """
    Compose the full prompt sent to Gemini, combining:
      - Firebase knowledge (highest priority factual source)
      - Conversation history (for memory/context)
      - The current user message
    """
    parts = []

    # 1. Firebase knowledge block
    if firebase_data and firebase_data.strip():
        parts.append(
            "<firebase_context>\n"
            "The following is domain-specific data from the knowledge base.\n"
            "Use this as your primary factual source for domain-specific questions.\n\n"
            f"{firebase_data.strip()}\n"
            "</firebase_context>"
        )
    else:
        parts.append(
            "<firebase_context>\n"
            "No domain-specific data is currently available in the knowledge base.\n"
            "Use your own knowledge within the allowed domain.\n"
            "</firebase_context>"
        )

    # 2. Conversation history block
    if history:
        # Keep only the last MAX_HISTORY_TURNS turns to manage token usage
        recent = history[-MAX_HISTORY_TURNS:]
        history_text = "\n".join(
            f"{'User' if item['role'] == 'user' else 'Assistant'}: {item['content']}"
            for item in recent
        )
        parts.append(
            "<conversation_history>\n"
            f"{history_text}\n"
            "</conversation_history>"
        )

    # 3. Current user message
    parts.append(f"User: {user_message}")

    return "\n\n".join(parts)


def call_gemini(prompt: str) -> str:
    """
    Send a prompt to Gemini and return the text response.
    Raises RuntimeError on failure.
    """
    if not gemini_client:
        raise RuntimeError(
            "Gemini API key is not configured. "
            "Please set the GEMINI_API_KEY environment variable."
        )

    response = gemini_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.4,          # balanced: factual but readable
            max_output_tokens=1024,
        ),
    )
    return response.text


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    """Serve the chatbot frontend."""
    return render_template("index.html", chatbot_title=CHATBOT_TITLE)


@app.route("/api/chat", methods=["POST"])
def chat():
    """
    Process a chat request.

    Expected JSON body:
      {
        "message":  "<user's message>",
        "history":  [{"role": "user"|"assistant", "content": "..."}]
      }

    Returns:
      {"reply": "<AI response>"}
    or on error:
      {"error": "<safe error message>"}
    """
    try:
        data = request.get_json(force=True, silent=True)
        if not data:
            return jsonify({"error": "Invalid JSON in request body."}), 400

        user_message = data.get("message", "").strip()
        if not user_message:
            return jsonify({"error": "Message cannot be empty."}), 400

        history = data.get("history", [])
        if not isinstance(history, list):
            history = []

        # Retrieve Firebase knowledge relevant to this query
        firebase_data = get_relevant_knowledge(user_message)

        # Build the full prompt
        prompt = build_prompt(user_message, history, firebase_data)

        # Call Gemini
        reply = call_gemini(prompt)

        return jsonify({"reply": reply})

    except RuntimeError as e:
        # Configuration errors (missing API key, Firebase key, etc.)
        logger.error(f"Runtime error in /api/chat: {e}")
        return jsonify({"error": str(e)}), 503

    except Exception as e:
        # Catch-all — never expose internal details to the frontend
        logger.error(f"Unexpected error in /api/chat: {e}", exc_info=True)
        return jsonify({
            "error": "An unexpected error occurred. Please try again."
        }), 500


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5000)
