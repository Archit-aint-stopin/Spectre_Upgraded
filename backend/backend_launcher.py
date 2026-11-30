import os
from pathlib import Path
from multiprocessing import freeze_support

data_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Spectre" / "data"
data_dir.mkdir(parents=True, exist_ok=True)

os.environ["SPECTRE_DB_PATH"] = str(data_dir / "spectre.db")

import uvicorn
from app.main import app

if __name__ == "__main__":
    freeze_support()
    uvicorn.run(app, host="127.0.0.1", port=8001, log_level="info")
