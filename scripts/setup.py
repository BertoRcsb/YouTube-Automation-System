#!/usr/bin/env python3

import subprocess
import sys
from pathlib import Path


def run_command(cmd, description):
    print(f"\n{'='*60}")
    print(f"▶ {description}")
    print(f"{'='*60}")
    result = subprocess.run(cmd, shell=True)
    if result.returncode != 0:
        print(f"✗ Failed: {description}")
        sys.exit(1)
    print(f"✓ {description}")


def main():
    project_root = Path(__file__).parent.parent

    print("\n" + "="*60)
    print("YouTube Automation System - Setup")
    print("="*60)

    run_command("pip install --upgrade pip setuptools wheel", "Upgrading pip, setuptools, wheel")

    run_command("pip install -e '.[dev]'", "Installing project and dev dependencies")

    run_command("ruff check . || true", "Running Ruff linter")

    run_command("mypy src/ --ignore-missing-imports || true", "Running mypy type checking")

    print("\n" + "="*60)
    print("✓ Setup complete!")
    print("="*60)
    print("\nNext steps:")
    print("  1. Create .env file: cp .env.example .env")
    print("  2. Start services: make dev")
    print("  3. Run migrations: make migrate")
    print("  4. Setup YouTube OAuth: make oauth")
    print("  5. Check health: make health")
    print("  6. Sync videos: make sync")


if __name__ == "__main__":
    main()
