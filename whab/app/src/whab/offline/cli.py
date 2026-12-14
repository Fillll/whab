"""Help and fail-closed CLI boundary. Never log paths, file contents or tracebacks."""

import argparse
import json

from .archive import Refused
from .runtime import transfer

GUIDE = """Stop the service, launcher and scheduled jobs. Use a separate private 32-byte
random key file, for example (umask 077 && openssl rand -out /private/lab/key 32).
Use absolute paths. The archive includes both environments, credentials and keys.
Transfer the key separately. Use the same WHAB version at each end.
For a legacy source checkout containing a runtime, add --runtime-only to both
export commands. Inspect the selection, file count and ledger counts. Unclassified
files require review. Never delete them or skip a failed check to force export.

  python -m whab offline export --environment sandbox --home /private/lab/source --archive /private/lab/save --key-file /private/lab/key
  python -m whab offline restore --environment sandbox --home /srv/lab/fresh --archive /srv/lab/save --key-file /srv/lab/key
  python -m whab offline verify --environment sandbox --home /srv/lab/fresh --key-file /srv/lab/key

Export and restore each preview first. Check ledger, saved budget and journal counts.
Repeat each command with --apply and its own fingerprint. Verify offline before
starting the only writer. Retry the same restore after interruption. Never overwrite
a home or run both copies. For reversal after writes export again to a new path.
Unsupported external paths, machine-specific workers and open writers must be
resolved on the source. Never edit lock files or discard recovery state."""


def main(argv):
    parser = argparse.ArgumentParser(
        prog="python -m whab offline",
        allow_abbrev=False,
        description="Transfer a complete stopped local runtime.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=GUIDE,
    )
    parser.add_argument("action", choices=("export", "restore", "verify"))
    parser.add_argument(
        "--home", required=True, help="Private source or unused destination directory"
    )
    parser.add_argument(
        "--environment",
        choices=("production", "sandbox"),
        required=True,
        help="Bind both commands to the same explicit operational environment",
    )
    parser.add_argument(
        "--key-file", required=True, help="Private random key file, outside the home"
    )
    parser.add_argument(
        "--archive", help="New encrypted file for export or authenticated input for restore"
    )
    parser.add_argument(
        "--include-budget-file",
        dest="include",
        action="append",
        default=[],
        help="Approve one referenced external .whab file for relocation into the new home. Repeat per file.",
    )
    parser.add_argument(
        "--runtime-only",
        action="store_true",
        help="Export only WHAB state from a stopped mixed checkout. Exclude code, build trees and caches. Refuse unknown data.",
    )
    parser.add_argument("--apply", metavar="FINGERPRINT", help="Apply this exact preview only")
    args = parser.parse_args(argv)
    if args.action != "verify" and not args.archive:
        parser.error("Provide --archive.")
    try:
        print(json.dumps(transfer(**vars(args))))
        return
    except Refused as error:
        code = str(error)
    except BlockingIOError:
        code = "busy"
    except Exception:
        code = "validation_failed"
    parser.error(
        f"{code}. Keep the source and archive intact. Check ownership, key, stopped state and the original preview."
    )
