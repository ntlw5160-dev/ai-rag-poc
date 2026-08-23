# GraphDB V2 isolated runtime setup

This branch keeps the current system unchanged and runs a second isolated runtime:

- FastAPI V2: `10.11.11.12:8002`
- Streamlit V2: `10.11.11.13:8502`
- PostgreSQL V2 database: `rfp_analysis_graph` on the existing PostgreSQL server
- ChromaDB V2: `10.11.11.13:8003`
- Chroma collection: `rfp_graph_knowledge_chunks`
- Local files: `%LOCALAPPDATA%\RFP-Analysis-System-GraphDB`

The real `backend/.env` remains local and is not committed.

## Notebook 2 (10.11.11.12)

```powershell
cd 'C:\Users\KIM GA RYANG\Documents\GitHub\Cursor-AI-GraphDB'
git pull origin Cursor-AI-GraphDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup_graphdb_v2_env.ps1 -SourceEnv 'C:\Users\KIM GA RYANG\Documents\GitHub\Cursor-AI\backend\.env'
powershell -ExecutionPolicy Bypass -File .\scripts\notebook2_init_graphdb_db.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\notebook2_start_api_graphdb.ps1
```

Verify:

```powershell
Invoke-RestMethod -Uri http://10.11.11.12:8002/health -TimeoutSec 10
```

## Notebook 3 (10.11.11.13)

```powershell
cd 'C:\Users\GIT\Documents\GitHub\Cursor-AI-GraphDB'
git pull origin Cursor-AI-GraphDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup_graphdb_v2_env.ps1 -SourceEnv 'C:\Users\GIT\Documents\GitHub\Cursor-AI\backend\.env'
powershell -ExecutionPolicy Bypass -File .\scripts\notebook3_start_chroma_graphdb.ps1
```

Open another PowerShell terminal:

```powershell
cd 'C:\Users\GIT\Documents\GitHub\Cursor-AI-GraphDB'
powershell -ExecutionPolicy Bypass -File .\scripts\notebook3_start_ui_graphdb.ps1
```

Verify:

```powershell
Invoke-RestMethod -Uri http://10.11.11.13:8003/api/v2/heartbeat -TimeoutSec 10
```

Open `http://10.11.11.13:8502` after FastAPI, ChromaDB, and Streamlit are running.

## Notebook 3 automatic pull and Streamlit restart

Run the following once in an elevated PowerShell on Notebook 3. The first task
pulls `Cursor-AI-GraphDB` every 30 seconds. The second task keeps port 8502
running and restarts Streamlit whenever the checked-out Git commit changes.

```powershell
cd 'C:\Users\GIT\Documents\GitHub\Cursor-AI-GraphDB'
powershell -ExecutionPolicy Bypass -File .\scripts\install_auto_pull_task.ps1 `
  -Branch Cursor-AI-GraphDB `
  -TaskName 'Cursor-AI GraphDB Auto Pull'
powershell -ExecutionPolicy Bypass -File .\scripts\install_server_startup_task.ps1 `
  -Role Notebook3GraphDB `
  -TaskName 'Cursor-AI GraphDB Streamlit Watchdog'
```

Logs are written under `.git\runtime-logs`. The auto-pull log is
`.git\auto-pull.log`.

The existing ports `8000`, `8501`, and `8001` are not changed or stopped by these scripts.
