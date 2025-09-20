"""
Vercel API handler for FastAPI backend
This serves as the entry point for Vercel serverless functions
"""

import sys
import os
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from backend.main import app
from fastapi.middleware.wsgi import WSGIMiddleware

# For Vercel serverless functions, we need to export the FastAPI app
# Vercel will automatically detect and use this
app_for_vercel = app

# Optional: Add Vercel-specific middleware or configuration here
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
