#!/usr/bin/env python
"""
check_preflight.py -- Verify the Hugging Face side works BEFORE renting a GPU.

The failure this exists to prevent: a READ token passes `whoami` perfectly
happily and only fails at the moment you try to upload -- which, on run day, is
after the model is trained and while the node bills at ~$24/hour.

Two levels:

    python scripts/check_preflight.py
        Reads the stored token, prints who you are and what scopes it has.
        Makes no changes to your account.

    python scripts/check_preflight.py --test-write
        The real proof. Creates a PRIVATE throwaway repo, uploads a small file,
        reads it back, then DELETES the repo. Exercises the exact API calls
        push_to_hf.py uses. Leaves nothing behind.

Log in first (interactive, so run it in your own terminal -- the token never
needs to be pasted into a chat):

    .venv\\Scripts\\hf.exe auth login
"""

import argparse
import sys
from datetime import datetime, timezone


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-write", action="store_true",
                    help="Create, write to, and delete a private throwaway repo to prove write access.")
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

    try:
        from huggingface_hub import HfApi, get_token
    except ImportError:
        print("ERROR: huggingface_hub not installed. `pip install huggingface_hub`", file=sys.stderr)
        raise SystemExit(1)

    token = get_token()
    if not token:
        print(
            "ERROR: no Hugging Face token found.\n"
            "  Log in with:  .venv\\Scripts\\hf.exe auth login\n"
            "  (or set the HF_TOKEN environment variable)",
            file=sys.stderr,
        )
        raise SystemExit(1)

    api = HfApi(token=token)

    try:
        info = api.whoami()
    except Exception as e:
        print(f"ERROR: token rejected by Hugging Face: {e}", file=sys.stderr)
        raise SystemExit(1)

    user = info.get("name", "<unknown>")
    print(f"  Logged in as : {user}")
    print(f"  Account type : {info.get('type', '?')}")

    # Inspect the token's declared permissions. Field layout has moved around
    # between hub versions, so probe defensively rather than assuming.
    auth = info.get("auth", {}) or {}
    access = auth.get("accessToken", {}) or {}
    role = access.get("role") or auth.get("type") or "unknown"
    print(f"  Token role   : {role}")

    if isinstance(role, str) and role.lower() in {"read", "fineGrained".lower()}:
        print(
            f"\n  WARNING: token role reports '{role}'. If this is a read-only token, "
            f"the upload on run day WILL fail.\n"
            f"  Run with --test-write to find out for certain, now, for free.",
            file=sys.stderr,
        )

    if not args.test_write:
        print("\nRead-only check passed. Run with --test-write to prove upload actually works.")
        return

    # ---- Real write test ----
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    repo_id = f"{user}/preflight-check-{stamp}"
    print(f"\n  Creating private test repo: {repo_id}")

    try:
        api.create_repo(repo_id=repo_id, repo_type="model", private=True, exist_ok=True)
    except Exception as e:
        print(f"\nFAILED at create_repo: {e}\n"
              f"Your token cannot create repos. You need a WRITE token.", file=sys.stderr)
        raise SystemExit(1)

    ok = False
    try:
        payload = f"nanochat preflight check {stamp}\n".encode()
        api.upload_file(
            path_or_fileobj=payload,
            path_in_repo="preflight.txt",
            repo_id=repo_id,
            repo_type="model",
        )
        print("  Upload       : OK")

        files = api.list_repo_files(repo_id=repo_id, repo_type="model")
        assert "preflight.txt" in files, f"uploaded file missing from {files}"
        print("  Read back    : OK")
        ok = True
    except Exception as e:
        print(f"\nFAILED during upload/verify: {e}", file=sys.stderr)
    finally:
        # Always clean up, even if the upload failed partway.
        try:
            api.delete_repo(repo_id=repo_id, repo_type="model")
            print("  Cleanup      : test repo deleted")
        except Exception as e:
            print(f"\n  WARNING: could not delete {repo_id}: {e}\n"
                  f"  Delete it manually at https://huggingface.co/{repo_id}/settings",
                  file=sys.stderr)

    if not ok:
        raise SystemExit(1)

    print("\n" + "=" * 60)
    print("  WRITE ACCESS CONFIRMED. The run-day upload will work.")
    print("=" * 60)


if __name__ == "__main__":
    main()
