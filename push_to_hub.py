"""
One-command Hugging Face Space deployer.

Usage (from the outer repo root, PowerShell):

    .\.venv\Scripts\Activate.ps1
    pip install "huggingface-hub>=0.23,<1.0"
    huggingface-cli login          # paste your HF token with 'write' scope
    python deploy\huggingface_space\push_to_hub.py --space-name voice-clone-cloud

Re-run any time to update the Space — existing files are overwritten.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy this folder to a Hugging Face Space.")
    parser.add_argument(
        "--space-name",
        default="voice-clone-cloud",
        help="Space repo name (the part after your username). Default: voice-clone-cloud",
    )
    parser.add_argument(
        "--owner",
        default=None,
        help="HF username or org. Defaults to the logged-in user.",
    )
    parser.add_argument(
        "--private",
        action="store_true",
        help="Create the Space as private (default is public).",
    )
    parser.add_argument(
        "--commit-message",
        default="Deploy voice-clone-cloud UI",
        help="Commit message for this upload.",
    )
    args = parser.parse_args()

    try:
        from huggingface_hub import HfApi, whoami
    except ImportError:
        print("ERROR: huggingface-hub is not installed.", file=sys.stderr)
        print("  pip install 'huggingface-hub>=0.23,<1.0'", file=sys.stderr)
        return 2

    api = HfApi()

    # Determine owner
    owner = args.owner
    if not owner:
        try:
            info = whoami()
            owner = info.get("name") or info.get("fullname")
        except Exception as exc:
            print(f"ERROR: could not detect your HF username: {exc}", file=sys.stderr)
            print("Run `huggingface-cli login` first, or pass --owner <username>.", file=sys.stderr)
            return 2

    repo_id = f"{owner}/{args.space_name}"
    print(f"→ Target Space: {repo_id}")

    # Create the Space if it doesn't exist. `exist_ok=True` is idempotent.
    print("→ Creating / verifying Space repo (sdk=gradio) ...")
    api.create_repo(
        repo_id=repo_id,
        repo_type="space",
        space_sdk="gradio",
        private=args.private,
        exist_ok=True,
    )

    # Upload this folder's contents to the Space root.
    folder = Path(__file__).resolve().parent
    print(f"→ Uploading files from: {folder}")
    api.upload_folder(
        folder_path=str(folder),
        repo_id=repo_id,
        repo_type="space",
        commit_message=args.commit_message,
        # Don't ship the deploy script itself or its docs inside the Space.
        ignore_patterns=[
            "push_to_hub.py",
            "DEPLOY.md",
            "__pycache__",
            "**/__pycache__",
            "*.pyc",
        ],
    )

    public_url = f"https://{owner}-{args.space_name}.hf.space"
    settings_url = f"https://huggingface.co/spaces/{repo_id}/settings"

    print()
    print("✅ Upload complete.")
    print()
    print(f"   Public URL : {public_url}")
    print(f"   Settings   : {settings_url}")
    print()
    print("Next steps:")
    print("  1. Open the Settings URL above.")
    print("  2. Scroll to 'Variables and secrets' and add:")
    print("       MINIMAX_API_KEY            (required)")
    print("       CHATTERBOX_API_BASE_URL    (required)")
    print("       MINIMAX_GROUP_ID           (optional)")
    print("       CHATTERBOX_API_KEY         (optional)")
    print("  3. The Space will restart automatically. First build takes ~2 min.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
