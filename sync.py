import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, UploadFile, HTTPException
from fastapi.responses import FileResponse

router = APIRouter()

DB_PATH = "database.db"
RESULT_DIR = Path("./results")

@router.get("/sync/export")
async def export_data():
    db_file = Path(DB_PATH)
    if not db_file.exists():
        raise HTTPException(status_code=404, detail="Database not found")
    return FileResponse(
        path=db_file,
        media_type="application/x-sqlite3",
        filename="database.db"
    )

@router.post("/sync/import")
async def import_data(file: UploadFile):
    db_file = Path(DB_PATH)
    contents = await file.read()
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp:
            tmp.write(contents)
            tmp_path = tmp.name

        try:
            conn = sqlite3.connect(tmp_path)
            try:
                cursor = conn.execute("PRAGMA integrity_check")
                row = cursor.fetchone()
                if row is None or row[0] != "ok":
                    raise HTTPException(
                        status_code=400,
                        detail="Invalid SQLite database: integrity check failed",
                    )
            finally:
                conn.close()
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=400,
                detail="Invalid SQLite database: integrity check failed",
            )

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = Path(f"{DB_PATH}.bak.{timestamp}")

        if db_file.exists():
            shutil.copyfile(db_file, backup_path)

        shutil.copyfile(tmp_path, db_file)

        return {
            "message": "Database imported successfully",
            "backup": backup_path.name,
            "status": "success",
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to import database: {e}")
    finally:
        if tmp_path is not None:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
