"""Local development launcher for TripMate AI.

Run with: .\.venv\Scripts\python.exe run.py
"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "backend.app.main:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
    )
