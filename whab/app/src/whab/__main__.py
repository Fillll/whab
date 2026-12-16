"""Run with: .venv/bin/python -m whab"""

import argparse
import asyncio
import json
import os
import ssl

import uvicorn

from . import __version__
from .config import Settings
from .tls import validate_tls


def main():
    import sys

    if sys.argv[1:2] == ["offline"]:
        from whab.offline.cli import main as offline
        return offline(sys.argv[2:])
    parser = argparse.ArgumentParser(description="Run WHAB on this computer.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="For stopped full-home transfers see python -m whab offline --help.\n"
        "Offline journal identity recovery (macOS, stopped runtime only):\n"
        "  python -m whab --home /private/fictional-runtime --environment sandbox --recover-journal-locks\n"
        "Review the returned fingerprint and journal paths, then repeat with --apply FINGERPRINT.\n"
        "Ordinary CLI equivalent: whab runtime recover-journal-locks --home PATH --environment sandbox.\n"
        "Recovery backs up every selected journal before changing only its native lock identity.\n"
        "It preserves revisions, saved decisions, pending operations and financial data. All owners\n"
        "must be stopped. Changed tokens, inodes, payloads, scopes or previews are refused. After\n"
        "an interruption retry the SAME --apply fingerprint; completed records are not repeated.\n"
        "Backups are private and remain in the runtime. Never delete or reset journals to start WHAB.")
    parser.add_argument("--version", action="version", version=f"WHAB {__version__}")
    parser.add_argument("--home", help="Private runtime home (also WHAB_HOME)")
    parser.add_argument("--environment", choices=("sandbox", "production"), help="Explicit runtime environment")
    parser.add_argument("--transient", action="store_true", help="Choose a private port and exit when CLI work finishes unless an enabled interface needs a service")
    parser.add_argument("--serve", action="store_true", help="Keep the headless HTTPS service running explicitly")
    parser.add_argument("--run-jobs", action="store_true", help="Run due jobs through the active or temporary local host, then exit")
    parser.add_argument("--port", type=int, help="Local HTTPS port (default: PORT or 5173)")
    parser.add_argument("--budget", help="Open a portable .whab budget file")
    parser.add_argument("--budget-password-env", metavar="VARIABLE", help="Read the budget password from this environment variable")
    parser.add_argument("--create", metavar="NAME", help="Create the --budget file with this budget name")
    parser.add_argument("--copy", action="append", default=[], metavar="FILE", help="Also save the opened budget to this unused file location")
    parser.add_argument("--recover-plugins", action="store_true", help="Start minimal local plugin recovery without opening plugin factories")
    parser.add_argument("--recover-journal-locks", action="store_true", help="Offline read-only preview of legacy journal lock recovery; requires explicit --home and --environment")
    parser.add_argument("--apply", metavar="FINGERPRINT", help="With --recover-journal-locks only: back up and apply or resume the exact reviewed recovery fingerprint")
    parser.add_argument(
        "--reload", action="store_true", help="Reload Python files during development"
    )
    parser.add_argument("--household-config", metavar="FILE", action="append",
                        help="Serve a private household site over HTTPS with one configured startup budget. Use once with --serve, --home and --environment. "
                        "Owner-only JSON with hostname, address, port, budget_id, certificate and private_key. "
                        "Optional display_name sets the household label and page address, e.g. Garden uses /budgets/garden/. "
                        "Each budget, including Demo, requires its own passkey. Restrict network access before enabling.")
    parser.add_argument("--household-access", choices=("check", "invite-owner", "recover-owner", "invite-member", "recover-member", "remove-key"),
                        help="Use local People on the running household host from a private interactive terminal. Requires --home and --environment.")
    args = parser.parse_args()
    if args.household_access:
        allowed = {"home", "environment", "household_access"}
        if (not args.home or not args.environment or not os.path.isabs(args.home)
                or any(value not in (None, False, []) for key, value in vars(args).items() if key not in allowed)):
            parser.error("Use --household-access only with an absolute --home and explicit --environment.")
        from whab.household_operator import operate
        try:
            return operate(args.home, args.environment, args.household_access)
        except ValueError as error:
            parser.error(str(error))
    household = None
    if args.household_config:
        if (len(args.household_config) != 1 or not args.home or not args.environment or not args.serve
                or args.reload or args.recover_plugins or args.run_jobs or args.recover_journal_locks
                or args.transient or args.apply or args.create is not None or args.copy):
            parser.error("Use one --household-config with --serve, --home and --environment only for an existing installation.")
        from whab.household import Household
        try:
            household = Household.load(args.household_config[0])
        except ValueError as error:
            parser.error(str(error))
    if args.recover_journal_locks or args.apply is not None:
        if (not args.recover_journal_locks or not args.home or not args.environment
                or args.transient or args.serve or args.run_jobs or args.port is not None
                or args.budget or args.budget_password_env or args.create is not None
                or args.copy or args.recover_plugins or args.reload):
            parser.error("Use --recover-journal-locks with explicit --home and --environment, optionally --apply FINGERPRINT; do not combine it with startup or budget actions.")
        from whab.journal_recovery import JournalRecoveryError, recover_journal_locks
        try:
            print(json.dumps(recover_journal_locks(args.home, args.environment, apply=args.apply), ensure_ascii=False))
        except JournalRecoveryError as error:
            parser.error(f"{error.code}: {error}")
        return
    if args.home:
        os.environ["WHAB_HOME"] = args.home
    if args.environment:
        os.environ["WHAB_ENV"] = args.environment
    if args.run_jobs:
        from whab.scheduling import run_due_jobs
        run_due_jobs(args.home or os.environ.get("WHAB_HOME", os.getcwd()), args.environment or os.environ.get("WHAB_ENV", "sandbox"))
        return
    if args.transient:
        from whab.initialization import initialize_home
        initialize_home(os.environ.get("WHAB_HOME", os.getcwd()))
    if args.recover_plugins and (args.create is not None or args.copy or args.reload):
        parser.error("Use --recover-plugins separately from --create, --copy and --reload.")
    if (args.create is not None or args.copy) and not args.budget:
        parser.error("Use --budget FILE with --create or --copy.")
    if args.budget_password_env is not None:
        if not args.budget:
            parser.error("Use --budget FILE with --budget-password-env.")
        if not args.budget_password_env or args.budget_password_env not in os.environ:
            parser.error("The named budget password environment variable is not set.")
        os.environ["WHAB_BUDGET_PASSWORD_ENV"] = args.budget_password_env
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535.")
    if args.port is not None:
        os.environ["PORT"] = str(args.port)
    if args.create is not None and not args.create.strip():
        parser.error("Give the new budget a nonempty name.")
    if args.budget:
        from pathlib import Path

        path = Path(args.budget).expanduser().resolve()
        if args.create is not None:
            if path.exists():
                parser.error("Choose an unused file location for the new budget.")
            from whab.app import create_app
            from whab.budgets.session import BudgetSession

            initial = Settings.load()
            try:
                validate_tls(initial.tls_cert_file, initial.tls_key_file)
            except ValueError as error:
                parser.error(str(error))
            session = BudgetSession.create(initial.home, initial.plaid_env, args.create, initial.plugins, initial.storage, path=path)
            created = create_app(settings=initial, budget_session=session)
            try:
                # Construction owns journals/workers before ASGI startup.
                runtime = getattr(created.state, "budget_runtime", None)
                if runtime is not None:
                    asyncio.run(runtime.shutdown())
            finally:
                created.state.store.close()
        os.environ["WHAB_BUDGET"] = str(path)
    if args.copy:
        os.environ["WHAB_BUDGET_COPIES"] = os.pathsep.join(str(Path(path).expanduser().resolve()) for path in args.copy)
    settings = Settings.load(read_plugin_selection=False) if args.recover_plugins else Settings.load()
    try:
        validate_tls(settings.tls_cert_file, settings.tls_key_file)
    except ValueError as error:
        parser.error(str(error))
    if not args.reload and not args.recover_plugins:
        from whab.hosting import run_host
        from whab.plugins.effect_store import EffectError
        try:
            run_host(settings, transient=args.transient, persistent=args.serve or not args.transient,
                     **({"household": household} if household else {}))
        except EffectError as error:
            hint = " Stop WHAB, then inspect --recover-journal-locks --help." if error.code == "effect_identity_recovery_required" else ""
            parser.error(f"{error.code}: {error}{hint}")
        except (OSError, ValueError):
            parser.error("WHAB could not acquire its runtime or HTTPS listener. Reuse the running host or inspect its status.")
        return
    uvicorn.run(
        "whab.plugins.recovery:create_app" if args.recover_plugins else "whab.app:create_app",
        factory=True,
        host="127.0.0.1",
        port=args.port or settings.port,
        reload=args.reload,
        access_log=False,
        log_level="warning",
        ssl_certfile=str(settings.tls_cert_file),
        ssl_keyfile=str(settings.tls_key_file),
        ssl_version=ssl.PROTOCOL_TLS_SERVER,
        proxy_headers=False,
        forwarded_allow_ips="",
    )


if __name__ == "__main__":
    main()
