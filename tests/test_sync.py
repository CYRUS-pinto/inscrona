import os
from datetime import datetime, timedelta
from fastapi.testclient import TestClient

from main import app, PAIRING_TOKENS

client = TestClient(app)

PAIRING_TOKENS["test-token"] = {
    "url": "http://test",
    "expires": datetime.now() + timedelta(hours=1),
    "created": datetime.now(),
}

AUTH_HEADERS = {"Authorization": "Bearer test-token"}

def test_sync_export():
    response = client.get("/sync/export", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-sqlite3"
    assert response.headers["content-disposition"] == 'attachment; filename="database.db"'
    assert len(response.content) > 0

def test_sync_import():
    db_path = "database.db"
    backup_exists = os.path.exists(db_path)
    backup_content = None
    if backup_exists:
        with open(db_path, "rb") as f:
            backup_content = f.read()

    try:
        import sqlite3

        tmp_test_db = "test_import.db"
        conn = sqlite3.connect(tmp_test_db)
        conn.execute("CREATE TABLE test_table (id INTEGER, name TEXT)")
        conn.execute("INSERT INTO test_table VALUES (1, 'test_row')")
        conn.commit()
        conn.close()

        with open(tmp_test_db, "rb") as f:
            real_db_content = f.read()
        os.remove(tmp_test_db)

        response = client.post(
            "/sync/import",
            headers=AUTH_HEADERS,
            files={"file": ("test.db", real_db_content, "application/octet-stream")}
        )
        assert response.status_code == 200
        assert response.json()["status"] == "success"
        assert response.json()["backup"].startswith("database.db.bak.")
        
        with open(db_path, "rb") as f:
            assert f.read() == real_db_content
    finally:
        if backup_exists and backup_content is not None:
            with open(db_path, "wb") as f:
                f.write(backup_content)
        elif os.path.exists(db_path) and not backup_exists:
            os.remove(db_path)
