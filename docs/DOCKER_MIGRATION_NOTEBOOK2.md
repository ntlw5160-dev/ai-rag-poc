# Notebook 2 single-host Docker migration

The target layout is:

- Notebook 2 (`10.11.11.12`): Docker host and GPU model host
- Notebook 3 (`10.11.11.13`): source PostgreSQL and ChromaDB until validation completes
- Notebook 4 (`10.11.11.14`): source Neo4j until validation completes

Do not change Notebook 3 or Notebook 4 IP addresses during migration. Do not
remove source data until the restored Docker services have been verified.

The real `.env` files are not copied or committed by the migration scripts.

## Step 1: Back up Notebook 3

1. On Notebook 3, stop the GraphDB ChromaDB process on port `8003`. A live
   PostgreSQL database can be dumped safely, but ChromaDB must be stopped before
   its persistence directory is copied.
2. Keep PostgreSQL running.
3. Choose a dedicated backup directory that is not inside the ChromaDB or
   upload directory. An external drive or a temporary local directory with
   enough free space is suitable.
4. From the `AI-Docker` worktree, run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\notebook3_backup_for_docker.ps1 `
  -BackupRoot 'D:\AI-Docker-Migration'
```

If Notebook 3 uses an environment file outside this worktree, provide it
explicitly:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\notebook3_backup_for_docker.ps1 `
  -BackupRoot 'D:\AI-Docker-Migration' `
  -BackendEnv 'C:\path\to\backend\.env'
```

The output directory contains:

- `<database-name>.dump`: PostgreSQL custom-format dump
- `chroma\`: stopped ChromaDB persistence data
- `uploads\`: upload files, when that directory exists on Notebook 3
- `manifest.json`: source names, sizes, and file counts without passwords

An absent upload directory is reported as a warning because uploads handled by
the FastAPI service may already reside on Notebook 2. They are checked and
backed up separately before Docker volumes are created.

Do not continue to Step 2 unless the script ends with
`Notebook 3 Docker migration backup completed` and `manifest.json` exists.

## Remaining order

1. Back up Notebook 3 PostgreSQL and ChromaDB.
2. Back up Notebook 4 Neo4j.
3. Verify Notebook 2 Docker, disk, memory, and NVIDIA GPU integration.
4. Start the complete Docker stack on Notebook 2.
5. Restore Notebook 3 and Notebook 4 data into Docker volumes.
6. Verify UI, question analysis, relationship graphs, and GPU usage.
7. Preserve Notebook 3 and Notebook 4 as rollback sources.

## Install Docker Engine in Notebook 2 WSL

Docker Desktop is not required. After Ubuntu has been installed in WSL2, run
the installer from Windows PowerShell. The project path is passed to Ubuntu as
its `/mnt/c/...` equivalent:

```powershell
cd 'C:\Users\KIM GA RYANG\Documents\GitHub\AI-Docker'
git pull origin AI-Docker
wsl.exe -d Ubuntu -- bash '/mnt/c/Users/KIM GA RYANG/Documents/GitHub/AI-Docker/scripts/install_docker_engine_wsl.sh'
```

The script uses Docker's official Ubuntu apt repository, installs Docker
Engine and the Compose plugin, starts Docker, and runs the `hello-world`
verification container. It does not install Docker Desktop.

## Enable NVIDIA GPU access in Docker on Notebook 2

After WSL can see the NVIDIA GPU and the Docker Engine verification succeeds,
run the toolkit installer from the `AI-Docker` worktree:

```powershell
cd 'C:\Users\KIM GA RYANG\Documents\GitHub\AI-Docker'
git pull origin AI-Docker
wsl.exe -d Ubuntu -- bash '/mnt/c/Users/KIM GA RYANG/Documents/GitHub/AI-Docker/scripts/install_nvidia_container_toolkit_wsl.sh'
```

The script installs the NVIDIA Container Toolkit from NVIDIA's production apt
repository, configures the Docker runtime, restarts Docker, and runs NVIDIA's
sample GPU workload. Do not continue to the application stack until the script
ends with `NVIDIA Container Toolkit installation and Docker GPU verification
completed` and the container output lists the Notebook 2 NVIDIA GPU.
