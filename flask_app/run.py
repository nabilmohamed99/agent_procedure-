"""
Lancer : python flask_app/run.py
Puis ouvrir : http://localhost:5000
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask_app.server import app

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n  🟠 Procedure DeepAgent — Flask")
    print(f"  http://localhost:{port}\n")
    app.run(debug=False, host="0.0.0.0", port=port, threaded=True)
