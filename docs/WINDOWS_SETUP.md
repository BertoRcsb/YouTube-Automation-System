# Windows setup

This guide starts the local development stack on a new Windows 10/11 computer.
The application, PostgreSQL, Redis, Python, and FFmpeg run in Docker containers.
The services bind to `127.0.0.1` and are not exposed to the local network.

## Requirements

- 64-bit Windows 10 or 11.
- Git for Windows.
- Docker Desktop configured to use Linux containers, with its engine running.
- Enough free disk space for the Docker images, Python dependencies, and video files.

Host Python and FFmpeg are not required for the Docker workflow.

## Install and start

Open PowerShell in the folder where you want the project and run:

```powershell
git clone https://github.com/BertoRcsb/YouTube-Automation-System.git
Set-Location YouTube-Automation-System
.\scripts\setup_windows.ps1
```

The script creates a local `.env` from `.env.example` only when one does not
already exist, creates the ignored OAuth configuration folder, validates the
Compose file, builds the images, starts PostgreSQL and Redis, runs database
migrations, and then starts the full stack and waits for health checks. It never
downloads OAuth credentials or authorizes a YouTube account.

This creates a fresh local installation. GitHub contains the code and setup
instructions; it does not transfer database history, OAuth sessions, source
videos, or generated run assets from another computer.

When it finishes, the API documentation is at <http://localhost:8000/docs>.
Run `docker compose ps` to check service health and `docker compose logs -f` to
view logs. Stop services with `docker compose down`; this keeps database, Redis,
and keyring data in Docker volumes.

## Set up YouTube access on this computer

OAuth refresh tokens are stored in the local Docker keyring volume. They are
intentionally not stored in Git or copied from another computer. Authorize this
computer with the YouTube account that owns the expected channel.

1. In Google Cloud Console, enable YouTube Data API v3 and create an OAuth client
   for a Desktop application. Download its JSON file.
2. Put the file at `.config/youtube-automation/client_secret.json` in the project
   folder. This folder is ignored by Git and mounted into the API container.
3. Start the authorization command:

   ```powershell
   docker compose exec api python -m src.interfaces.cli.main oauth
   ```

4. Open the authorization URL printed in the terminal, sign in to the intended
   channel, and complete Google's consent screen. The browser must be on the same
   computer as Docker so the `localhost:8889` callback returns to this stack.
5. Check the setup:

   ```powershell
   docker compose exec -T api python -m src.interfaces.cli.main health
   ```

If you move to another computer, repeat OAuth there. Do not put refresh tokens,
client secrets, `.env` files, cookies, or local keyring data in GitHub.

## Safe publishing workflow

Preparing a real upload does not publish it. Review the generated
`READY_FOR_REVIEW` report and assets before approving a run:

```powershell
Copy-Item -LiteralPath 'C:\Videos\my-video.mp4' -Destination '.\storage\incoming\my-video.mp4'
docker compose exec api python -m src.interfaces.cli.main publish-local /app/storage/incoming/my-video.mp4 --final-privacy public
# Replace this example ID with the RUN_ID printed above.
docker compose exec api python -m src.interfaces.cli.main approve-run abc123def456
docker compose exec api python -m src.interfaces.cli.main resume-run abc123def456
```

Replace the example Windows source path with your video and the example run ID
with the ID printed by `publish-local`. The source file must be copied under the
repository's `storage/incoming` directory so it is visible inside the container.
Only run `approve-run` and `resume-run` after reviewing the report and
explicitly deciding to publish.

## Troubleshooting

- `docker` is not recognized: install Docker Desktop and Git, then reopen
  PowerShell.
- The Docker engine is unavailable: start Docker Desktop and wait for it to
  finish starting before running the setup script.
- Port 8000, 5432, or 6379 is occupied: stop the other service and rerun
  `docker compose up -d`.
- OAuth callback fails: ensure the browser and Docker are on the same computer,
  the stack is running, and port 8889 is free.
- The game/video workload is large: video rendering and Whisper transcription
  use CPU and disk; keep adequate free storage and let Docker allocate sufficient
  memory in Docker Desktop settings.
