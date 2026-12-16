---
name: inscrona-sync-architecture
description: Trigger this for data synchronization, API endpoints, or mobile-desktop pairing.
---
# Sync Architecture Skill
- **Endpoints:** Defined in `sync.py` and `main.py`.
- **Constraint:** Maintain atomic state during export/import.
- **Verification:** Run `tests/test_sync.py` to confirm state integrity.
