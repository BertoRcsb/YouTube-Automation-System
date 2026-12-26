#!/usr/bin/env bash
set -euo pipefail

# Capture and cleanup require the Linux kernel (including WSL), not native
# Windows shells. Refuse before touching storage or starting any subprocess.
if [[ "$(uname -s)" != Linux ]]; then
    printf '%s\n' 'Live capture scripts require Linux/WSL; native Windows is unsupported' >&2
    exit 1
fi

# Live monitor supervisor: manages yt-dlp capture with automatic restart,
# exponential backoff, and pre-flight cleanup of orphaned fragments and
# old failed attempts. Uses flock to prevent concurrent instances.

LOCK_FILE="${LOCK_FILE:-/tmp/live-monitor.lock}"
# Ancorado na raiz do repo, nao no CWD: sob systemd o WorkingDirectory pode ser
# outro, e um caminho relativo faria a limpeza operar na arvore errada (ou em
# nenhuma, silenciosamente).
REPO_ROOT="${REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
CAPTURE_ROOT="${CAPTURE_ROOT:-$REPO_ROOT/storage/live_capture}"
SUPERVISOR_LOG="$CAPTURE_ROOT/supervisor.log"
CLEANUP_FAILED_AFTER_DAYS="${CLEANUP_FAILED_AFTER_DAYS:-2}"
MAX_BACKOFF_SECONDS=$((15 * 60))  # 15 minutes
INITIAL_BACKOFF_SECONDS=30

# Protected files/directories that must NEVER be cleaned up (exact list)
PROTECTED_PATTERNS=(
    "storage/cookies.txt"
    "storage/changesets/"
    "private_upload_state.*.json"
    "evidence_manifest.json"
    "ready_for_review.json"
    "publication_receipt.json"
    "*.info.json"
)

# Initialize logging
log_json() {
    local event="$1"
    local message="${2:-}"
    local timestamp=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    local pid="$$"

    if [ -z "$message" ]; then
        printf '{"timestamp":"%s","event":"%s","pid":%d}\n' "$timestamp" "$event" "$pid" >> "$SUPERVISOR_LOG"
    else
        # Escape JSON string properly
        message=$(printf '%s' "$message" | sed 's/\\/\\\\/g; s/"/\\"/g; s/$//' | tr '\n' ' ')
        printf '{"timestamp":"%s","event":"%s","pid":%d,"message":"%s"}\n' "$timestamp" "$event" "$pid" "$message" >> "$SUPERVISOR_LOG"
    fi
}

# Clean up supervisor log if it gets too large (> 10MB)
rotate_supervisor_log() {
    if [ -f "$SUPERVISOR_LOG" ]; then
        local size=$(stat -f%z "$SUPERVISOR_LOG" 2>/dev/null || stat -c%s "$SUPERVISOR_LOG" 2>/dev/null || echo 0)
        if [ "$size" -gt $((10 * 1024 * 1024)) ]; then
            mv "$SUPERVISOR_LOG" "$SUPERVISOR_LOG.$(date +%s)"
            log_json "log_rotated"
        fi
    fi
}

# Check if a path matches any protected pattern
is_protected() {
    local path="$1"
    for pattern in "${PROTECTED_PATTERNS[@]}"; do
        # Use bash pattern matching: convert glob to bash pattern
        # Handle directory patterns (ending with /)
        if [[ "$pattern" == */ ]]; then
            # Directory pattern: match full path or any subpath
            local dir_pattern="${pattern%/}"
            if [[ "$path" == "$dir_pattern"/* ]] || [[ "$path" == "$dir_pattern" ]]; then
                return 0
            fi
        else
            # Glob pattern: convert * to ? for simple matching
            # private_upload_state.*.json -> matches private_upload_state.ANYTHING.json
            # *.info.json -> matches ANYTHING.info.json
            local bash_pattern="${pattern//\*/[!\/]*}"
            if [[ "$path" == $bash_pattern ]]; then
                return 0
            fi
        fi
    done
    return 1
}

# Clean up orphaned fragments and old failed attempts
# Only runs when no capture is in progress
cleanup_artifacts() {
    local cleanup_attempted=0

    # Remove orphaned fragment files (*.part-Frag*)
    if [ -d "$CAPTURE_ROOT" ]; then
        while IFS= read -r -d '' file; do
            if ! is_protected "$file"; then
                log_json "cleanup_orphaned_fragment" "$file"
                rm -f "$file"
                cleanup_attempted=1
            fi
        done < <(find "$CAPTURE_ROOT" -name "*.part-Frag*" -print0 2>/dev/null)
    fi

    # Remove old _broken_attempt_* and _failed_attempt_* directories
    local find_days=$((CLEANUP_FAILED_AFTER_DAYS + 1))
    if [ -d "$CAPTURE_ROOT" ]; then
        while IFS= read -r -d '' dir; do
            if ! is_protected "$dir"; then
                log_json "cleanup_failed_attempt" "$dir"
                rm -rf "$dir"
                cleanup_attempted=1
            fi
        # maxdepth 2: os restos ficam tanto na raiz (sdkDoaqrDC4_failed_attempt_*)
        # quanto dentro do diretorio do video (KP8Lk2P90Uc/_broken_attempt_*).
        # Com maxdepth 1 o segundo caso -- que foi o de 642 MB -- passaria batido.
        done < <(find "$CAPTURE_ROOT" -mindepth 1 -maxdepth 2 -type d \
            \( -name "*_broken_attempt_*" -o -name "*_failed_attempt_*" \) \
            -mtime "+$CLEANUP_FAILED_AFTER_DAYS" -print0 2>/dev/null)
    fi

    if [ "$cleanup_attempted" -eq 0 ]; then
        log_json "cleanup_no_artifacts"
    fi
}

# Calculate backoff with exponential growth
calculate_backoff() {
    local attempt=$1
    local backoff=$INITIAL_BACKOFF_SECONDS

    # Exponential growth: 30, 60, 120, 240, ...
    for ((i = 1; i < attempt; i++)); do
        backoff=$((backoff * 2))
        if [ "$backoff" -gt "$MAX_BACKOFF_SECONDS" ]; then
            backoff=$MAX_BACKOFF_SECONDS
            break
        fi
    done

    echo "$backoff"
}

# Write capture attempt record
record_attempt() {
    local exit_code=$1
    local duration=$2
    local reason="${3:-}"
    local timestamp=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    local attempt_file="$CAPTURE_ROOT/capture_attempt.$(date +%s).json"

    cat > "$attempt_file" <<EOF
{
  "timestamp": "$timestamp",
  "exit_code": $exit_code,
  "duration_seconds": $duration,
  "reason": "$reason"
}
EOF
}

# Signal handlers for clean shutdown
cleanup_on_signal() {
    local signal=$1
    log_json "supervisor_signal_received" "signal=$signal"

    if [ -n "${YT_DLP_PID:-}" ] && kill -0 "$YT_DLP_PID" 2>/dev/null; then
        log_json "terminating_yt_dlp" "pid=$YT_DLP_PID"
        kill -TERM "$YT_DLP_PID" 2>/dev/null || true
        sleep 5
        kill -KILL "$YT_DLP_PID" 2>/dev/null || true
    fi

    log_json "supervisor_exiting" "signal=$signal"
    rm -f "$LOCK_FILE"
    exit 128 + "$signal"
}

# Main loop
main() {
    # Create capture root
    mkdir -p "$CAPTURE_ROOT"

    # Set up signal handlers only during main execution
    trap 'cleanup_on_signal 15' SIGTERM
    trap 'cleanup_on_signal 2' SIGINT

    # Acquire lock - fail if another instance is running
    exec 200>"$LOCK_FILE"
    if ! flock -n 200; then
        log_json "supervisor_already_running"
        echo "Another live monitor is already running. Use 'flock -u /tmp/live-monitor.lock' to unlock."
        exit 1
    fi

    log_json "supervisor_started" "pid=$$ channel=$LIVE_CHANNEL_URL"
    rotate_supervisor_log

    local attempt=1
    local last_success_time=$(date +%s)

    while true; do
        # Cleanup before starting capture
        cleanup_artifacts

        # Wait with backoff before retry
        if [ "$attempt" -gt 1 ]; then
            local backoff=$(calculate_backoff "$attempt")
            log_json "backoff_wait" "seconds=$backoff attempt=$attempt"
            sleep "$backoff"
        fi

        # Start capture and record timing
        local start_time=$(date +%s)
        log_json "capture_attempt_starting" "attempt=$attempt"

        YT_DLP_PID=""
        if "$SCRIPTS_DIR/monitor_channel_live.sh" &
        then
            YT_DLP_PID=$!
            log_json "yt_dlp_started" "pid=$YT_DLP_PID"

            # Wait for process with signal forwarding
            wait "$YT_DLP_PID" 2>/dev/null || {
                local exit_code=$?
                local duration=$(($(date +%s) - start_time))
                log_json "capture_attempt_failed" "exit_code=$exit_code duration=$duration"
                record_attempt "$exit_code" "$duration" "yt-dlp exit code $exit_code"
                attempt=$((attempt + 1))
                continue
            }

            # Successful capture
            local duration=$(($(date +%s) - start_time))
            last_success_time=$(date +%s)
            log_json "capture_attempt_succeeded" "duration=$duration"
            record_attempt 0 "$duration" "success"
            attempt=1  # Reset backoff on success
        else
            local exit_code=$?
            log_json "failed_to_start_yt_dlp" "exit_code=$exit_code"
            attempt=$((attempt + 1))
        fi
    done
}

# Only run main if script is executed directly (not sourced)
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    # Ensure we're in the project root
    if [ ! -f "scripts/monitor_channel_live.sh" ]; then
        echo "Error: monitor_channel_live.sh not found. Run from project root."
        exit 1
    fi

    export SCRIPTS_DIR="scripts"
    main
fi
