# Live Monitor Operations Guide

## Overview

The live monitor system automatically captures the next native PlayStation 5 live stream from the configured YouTube channel, archives it at the best available quality (up to 1080p), and initializes the local evidence-gated Shorts workspace for post-processing.

The system consists of:
- **`monitor_channel_live.sh`**: Low-level yt-dlp wrapper that performs the actual capture
- **`live_monitor_supervisor.sh`**: Resilient supervisor that manages restarts, exponential backoff, and cleanup
- **`live-monitor.service`**: Optional systemd user unit for automated operation

## Configuration

### Environment Variables

Required:
- `LIVE_CHANNEL_URL`: YouTube channel URL to monitor (e.g., `https://www.youtube.com/@bertorcsb/live`)

Optional:
- `CLEANUP_FAILED_AFTER_DAYS`: Delete `_failed_attempt_*` and `_broken_attempt_*` directories older than N days (default: 2)

### Pre-flight Cleanup

The supervisor runs cleanup before each capture attempt to prevent storage exhaustion from orphaned fragments and old failed attempts.

**Files removed:**
- `*.part-Frag*` orphaned fragment files anywhere under `storage/live_capture/`
- `_broken_attempt_*` and `_failed_attempt_*` directories older than `CLEANUP_FAILED_AFTER_DAYS`

**Files PROTECTED (never removed):**
- `storage/cookies.txt` - OAuth session state
- `storage/changesets/` - Research snapshots
- `private_upload_state.*.json` - YouTube upload tracking
- `evidence_manifest.json`, `ready_for_review.json`, `publication_receipt.json` - Pipeline state
- `*.info.json` - yt-dlp metadata

This list is hardcoded in the supervisor; do not edit without understanding implications.

## Operating Modes

### Mode 1: Manual Foreground (Development/Testing)

```bash
cd ~/Projects/YouTube-Automation-System
export LIVE_CHANNEL_URL="https://www.youtube.com/@bertorcsb/live"
./scripts/live_monitor_supervisor.sh
```

**Pros:** Direct visibility, signal-safe shutdown (Ctrl+C).  
**Cons:** Requires open terminal session; dies when you close the window.

### Mode 2: systemd User Unit (WSL2 with systemd enabled)

WSL2 does not run systemd by default. To enable it:

1. Edit `/etc/wsl.conf` (in WSL2):
   ```ini
   [boot]
   systemd=true
   ```

2. Restart WSL2 (from PowerShell on the Windows host):
   ```powershell
   wsl.exe --terminate "Ubuntu-22.04"
   ```

3. Install the service:
   ```bash
   mkdir -p ~/.config/systemd/user
   cp deploy/systemd/live-monitor.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now live-monitor.service
   ```

4. Monitor status:
   ```bash
   systemctl --user status live-monitor
   journalctl --user -u live-monitor -f
   ```

**Pros:** Automatic restart on crash, survives logout, integrated logging.  
**Cons:** Requires WSL2 systemd support; distro restart still kills the service.

### Mode 3: Windows Task Scheduler (WSL2 without systemd)

WSL2 distros terminate when the last interactive session closes, so `systemd` is insufficient. For unattended operation without `systemd=true`, delegate to Windows Task Scheduler:

1. Create a Windows batch file (e.g., `C:\Users\<You>\launch-live-monitor.bat`):
   ```batch
   @echo off
   cd /d "C:\Users\<You>\Projects\YouTube-Automation-System"
   wsl.exe --user ronan ^
     --exec bash -c "cd ~/Projects/YouTube-Automation-System && export LIVE_CHANNEL_URL='https://www.youtube.com/@bertorcsb/live' && exec ./scripts/live_monitor_supervisor.sh"
   ```

2. Schedule in Task Scheduler:
   - Trigger: "At log on" (of your Windows user)
   - Action: `C:\Users\<You>\launch-live-monitor.bat`
   - Run whether user is logged in or not: **enabled**
   - Run with highest privileges: **enabled** (may be required for network access)

3. Test:
   ```powershell
   tasklist /FI "IMAGENAME eq wsl.exe" /V
   ```

**Pros:** Survives all WSL2 restarts and Windows shutdowns; runs on logon.  
**Cons:** Requires Windows admin, batch file per machine, no native systemd integration.

### Mode 4: Dedicated Always-On Host (Production Recommended)

For production, migrate the capture to a dedicated Linux server that remains always on:

1. Clone the repository on the host.
2. Install yt-dlp and Python runtime.
3. Use systemd (standard on most Linux distributions).

This eliminates WSL2's constraint that the distro terminates when no interactive session exists.

## Resilience and Recovery

### Exponential Backoff

On capture failure, the supervisor waits before retrying:
- Attempt 1 (immediate)
- Attempt 2: wait 30s
- Attempt 3: wait 60s
- Attempt 4: wait 120s
- ... up to 15 minutes

After a successful capture, the backoff counter resets.

### Capture Attempt Log

Each attempt records to `storage/live_capture/capture_attempt.<TIMESTAMP>.json`:

```json
{
  "timestamp": "2026-11-06T12:30:15Z",
  "exit_code": 0,
  "duration_seconds": 3600,
  "reason": "success"
}
```

**Exit codes:**
- `0` - Capture succeeded
- `1-127` - yt-dlp error (see `yt-dlp --help` for code meanings)
- `128+N` - Signal (e.g., `143` = SIGTERM)

### Supervisor Log

Structured JSON log at `storage/live_capture/supervisor.log` (rotated at 10 MB):

```json
{"timestamp":"2026-11-06T12:30:15Z","event":"supervisor_started","pid":12345}
{"timestamp":"2026-11-06T12:30:15Z","event":"capture_attempt_starting","pid":12345,"attempt":1}
{"timestamp":"2026-11-06T12:35:20Z","event":"capture_attempt_succeeded","pid":12345,"duration":305}
```

**Common events:**
- `supervisor_started`, `supervisor_exiting` - Lifecycle
- `supervisor_already_running` - Lock contention
- `backoff_wait` - Waiting before retry
- `capture_attempt_starting`, `capture_attempt_failed`, `capture_attempt_succeeded` - Attempt status
- `cleanup_orphaned_fragment`, `cleanup_failed_attempt` - Disk cleanup
- `supervisor_signal_received` - SIGTERM/SIGINT trap triggered

## Troubleshooting

### "Another live monitor is already running"

The `flock` at `/tmp/live-monitor.lock` is held by another supervisor instance. Check:

```bash
ps aux | grep live_monitor_supervisor
ps aux | grep yt-dlp
```

To force-unlock (use with caution):
```bash
rm /tmp/live-monitor.lock
# or: flock -u /tmp/live-monitor.lock  (if available)
```

### Supervisor exits immediately

- Check `storage/live_capture/supervisor.log` for error details.
- Verify `LIVE_CHANNEL_URL` is set: `echo $LIVE_CHANNEL_URL`
- Verify project structure: `ls -la scripts/monitor_channel_live.sh`

### Capture fails with "Did not get any data blocks" or "fragment X not found"

Network or server-side issue. Supervisor will retry with exponential backoff. Check:

```bash
tail -f storage/live_capture/supervisor.log
tail -f storage/live_capture/capture_attempt.*.json
```

If retries exhaust, review yt-dlp flags in `monitor_channel_live.sh` (e.g., `--fragment-retries`, `--wait-for-video`).

### Orphaned `*.part-Frag*` files accumulate despite cleanup

- Verify cleanup runs: `grep cleanup_orphaned_fragment storage/live_capture/supervisor.log`
- Confirm cleanup is not blocked by active capture: supervisor only cleans when no capture is running
- If files predate supervisor startup, manually clean: `find storage/live_capture -name "*.part-Frag*" -delete`

### Storage exhaustion despite cleanup

- Confirm `_failed_attempt_*` directories are old enough (> `CLEANUP_FAILED_AFTER_DAYS`): `find storage/live_capture -name "_failed_attempt_*" -exec stat {} \;`
- If cleanup is blocked, check: `lsof | grep live_capture` (files held open?)
- Manual cleanup of protected files is safe if you understand their purpose; see "Files PROTECTED" above.

## Integration with Live Shorts Pipeline

The post-capture hook calls:

```bash
python3 -m src.interfaces.cli.main live-shorts prepare <VIDEO_ID> <FILEPATH>
```

This prepares the captured stream for the evidence-gated Shorts workspace.

**Planned migration** (Fase 3): Replace with `live-graph run` when that command lands. See TODO comment in `monitor_channel_live.sh`.

## Historical Context

This system was created in response to real failures observed in the project:

- **2026-11-03, 2026-11-04**: Capture failures left `_failed_attempt_*` and `_broken_attempt_*` directories totaling ~675 MB on disk.
- **Root cause**: No automated cleanup; orphaned fragments and old retries accumulated until storage constraint hit.
- **Solution**: Pre-flight cleanup loop with protected-file safelist (this document).

Without this cleanup, repeated capture failures will exhaust storage in days on a typical channel.
