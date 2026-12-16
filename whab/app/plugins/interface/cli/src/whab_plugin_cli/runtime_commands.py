"""Explicitly scoped runtime maintenance through the public SDK."""

import argparse

lazy from whab.plugins import JournalRecoveryError, recover_journal_locks
lazy from whab.plugins.local import household_access

RUNTIME_HELP = """Use a private terminal with the running household host:
  whab --home /private/fictional-runtime --environment sandbox runtime household-access check
  Use check for private terminal readiness or check-approval for browser request readiness.
  approve-request reads one JSON decision from standard input and returns only status.

Recover a stopped runtime after a macOS mount identity change:
  whab runtime recover-journal-locks --home /private/fictional-runtime --environment sandbox
  whab runtime recover-journal-locks --home /private/fictional-runtime --environment sandbox --apply FINGERPRINT

Without --apply, preview the exact journal paths and fingerprint without changing
saved journals. Preview may create the private host ownership lock to exclude a
concurrent startup. Stop WHAB and all CLI jobs first. Review the preview, then use its
exact fingerprint to back up and repair only legacy journal lock identities.
Runtime maintenance requires explicit --home and --environment, even when a
profile or WHAB_HOME is configured. Journal recovery never connects to or starts the host.
"""

RECOVERY_HELP = RUNTIME_HELP + """
This handles legacy macOS device numbers changing across reboot/remount. It does
not repair ledger data, reset journals, clear uncertain writes or retry financial
operations. Saved scopes, revisions, receipts, pending decisions and journal
payloads remain unchanged. New identities use the stable local volume identity.
Changed lock tokens/inodes, invalid journals and a stale preview are refused.
All journals are validated and backed up before any selected identity changes.

The private backup remains under plugin-workers/journal-recovery/FINGERPRINT in
the selected runtime home. After interruption, retry the SAME --apply fingerprint
to resume its exact saved plan. count is the full plan size; repaired counts writes
in this invocation. A completed retry keeps the same plan/backup with repaired: 0.
Do not delete or edit recovery files. After success, start WHAB normally and verify reads.
Unsupported platforms fail before applying a legacy rebind.

JSON is the default. --format table shows status, count, fingerprint and every
selected relative journal path/action. Neither format includes journal payloads,
financial records, secrets or keys. --profile and --ca do not supply scope or open
a connection for this command. Help works offline without a profile or runtime.
"""


def add_runtime_parser(groups):
    runtime = groups.add_parser(
        "runtime", help="Household access and offline journal recovery",
        description="Inspect or recover private runtime metadata without starting WHAB.",
        epilog=RUNTIME_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = runtime.add_subparsers(dest="command", required=True)
    household = commands.add_parser(
        "household-access", help="Check local People or issue a private one-time setup code",
        description="Requires the running local host, absolute --home and explicit --environment. "
                    "Use check-approval for a status-only readiness check. Only on explicit owner request, "
                    "approve-request reads one JSON object from stdin with reference, name, role (view/edit/owner) "
                    "and target (startup/demo/named). Only named requires an exact unique budgetName. Demo is view only. "
                    "Manual codes and recovery require a private interactive terminal.",
    )
    household.add_argument(
        "action", choices=("check", "invite-owner", "recover-owner", "invite-member", "recover-member", "remove-key",
                           "check-approval", "approve-request"),
        help="Check readiness, approve a browser request, invite an owner or member, recover one passkey or remove it.",
    )
    recovery = commands.add_parser(
        "recover-journal-locks", help="Preview or apply backed-up, identity-only recovery on a stopped runtime",
        description="Recover legacy journal lock identities after a macOS reboot/remount.",
        epilog=RECOVERY_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    recovery.add_argument("--apply", metavar="FINGERPRINT",
                          help="Exact 64-character fingerprint from a reviewed preview; omit for read-only preview. Reuse it after interruption")
    recovery.add_argument("--format", choices=("json", "table"), default="json",
                          help="Complete JSON (default) or readable status and journal table")


def execute_runtime(args, error):
    if not args.home or not args.environment:
        raise error("Runtime maintenance requires explicit --home PATH and --environment sandbox|production; profiles and environment variables are not used.")
    if args.command == "household-access":
        try:
            return household_access(args.home, args.environment, args.action)
        except ValueError as failure:
            raise error(str(failure)) from None
    try:
        return recover_journal_locks(args.home, args.environment, apply=args.apply)
    except JournalRecoveryError as failure:
        raise error(f"{failure.code}: {failure}") from None


def runtime_table(result):
    lines = [f"Status: {result['status']}", f"Journals: {result['count']}",
             f"Fingerprint: {result['fingerprint']}"]
    if result['status'] == 'complete':
        lines.extend([f"Repaired: {result['repaired']}", f"Backup: {result['backup'] or 'none'}"])
    lines.append("Path\tKind\tAction")
    lines.extend(f"{row['path']}\t{row['kind']}\t{row['action']}" for row in result['journals'])
    return "\n".join(lines)
