"""Console discovery and binary transport for the optional Properties extension."""

import argparse
import base64
import json
import os
import sys
from hashlib import sha256
from pathlib import Path

from .transaction_commands import checked

FIELDS = {"mortgageId", "paymentId", "projectId", "disbursementId", "transactionId", "documentId",
          "tag", "category", "memo", "address", "offset", "date", "kind", "cost", "inService",
          "review", "name", "source", "reference", "period", "payee", "amount", "refundOf", "confirm",
          "lines", "targetId"}
COSTS = "hoa hoa-special closing repair maintenance appliance improvement".split()
LINES = "principal extra-principal interest escrow fees county-tax insurance rent".split() + COSTS
MANUAL = """Use property list for HOME_ID and its bound ACCOUNT_ID. Use property activity
for mortgage choices and paymentId, projectId, disbursementId or documentId.
Use property candidates for posted transaction IDs. Filters intersect. Use
the same budget and currency. Amounts are positive integer minor units.
YYYY-MM-DD dates run through today. Reads need budget read permission.
Edits require budget edit permission. They never change register entries.
Corrections replace a complete record. Retain all fields and its ID.
Use --dry-run to check a change. For payment set, submit the same arguments
with --confirm CODE from data.review.confirm in place of --dry-run.
An uncertain save requires readback and an identical retry with the original
request ID. A stale revision requires a new read and review. Errors are JSON.
No activation or data is available in Demo."""


def component(value):
    kind, _, rest = value.partition("=")
    number, _, label = rest.partition(":")
    if kind not in LINES or not number.isdecimal() or int(number) <= 0:
        raise argparse.ArgumentTypeError("Use KIND=POSITIVE_MINOR_UNITS or KIND=POSITIVE_MINOR_UNITS:LABEL.")
    return {"kind": kind, "amount": int(number), **({"label": label} if label else {})}


def add_activity(actions, write, guide):
    target = "HOME_ID --account-id ACCOUNT_ID"
    scope = target + " --currency USD"

    def group(key, summary):
        parser = actions.add_parser(key, help=summary, description=summary,
            formatter_class=argparse.RawDescriptionHelpFormatter, epilog=MANUAL + "\n\n" + guide)
        return parser.add_subparsers(dest="activity_action", required=True)

    def read(parent, verb, summary, example):
        parser = parent.add_parser(verb, help=summary, description=summary,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=f"Example after copying the IDs\n  whab Practice property {example}\n"
                   "Returns read-only JSON. Correct invalid IDs and repeat safely.\n\n" + MANUAL + "\n\n" + guide)
        parser.add_argument("propertyId", metavar="HOME_ID", help="Exact propertyId from property list")
        parser.add_argument("--account-id", dest="accountId", required=True, help="Home accountId from property list")
        return parser

    read(actions, "activity", "Read payments, escrow, projects, principal, cash flow, mortgage options and equity", "activity " + target)
    candidates = read(actions, "candidates", "Find up to 50 posted matches and remaining allocations without editing",
                      "candidates " + target + " --memo Maple")
    candidates.add_argument("--category", help="Exact category name or ID from trnx categories")
    candidates.add_argument("--tag", help="Exact tag name or ID from tags list")
    candidates.add_argument("--memo", help="Case-insensitive memo substring")
    candidates.add_argument("--address", action="store_true", default=None, help="Find this home's saved address in memo or merchant")
    candidates.add_argument("--transaction-id", dest="transactionId", help="Exact ID from trnx list")
    candidates.add_argument("--offset", type=int, help="Skip this many matches for the next page of 50")
    mortgage = group("mortgage", "Track one available mortgage balance for current equity")
    link = write(mortgage, "set", "Link an existing mortgage or explicitly clear the association",
                 f"mortgage set {scope} --mortgage-id LOAN_ID", MANUAL)
    choice = link.add_mutually_exclusive_group(required=True)
    choice.add_argument("--mortgage-id", dest="mortgageId", help="Same-currency loan ID from activity.mortgages")
    choice.add_argument("--clear", action="store_true", help="Keep the mortgage account and remove the link")

    for noun, description, example in (
        ("project", "Track costs and in-service dates across payments", "--name Roof --kind improvement --date 2024-02-12 --cost 400000"),
        ("payment", "Allocate existing cash movements without editing the ledger",
         "--transaction-id TX_ID --amount 60000 --line principal=30000 --line interest=25000 --line escrow=5000 --dry-run"),
        ("disbursement", "Record actual bills paid from escrow separately from deposits",
         '--date 2024-02-12 --kind county-tax --amount 30000 --payee County --period 2024 --reference A1 --source Statement'),
    ):
        parent = group(noun, description)
        ident = noun + "Id"
        flag = "--" + noun + "-id"
        remove = write(parent, "remove", "Remove one " + noun + " record and keep its history",
                       f"{noun} remove {scope} {flag} {noun.upper()}_ID", "Unlink dependent records and PDFs first. " + MANUAL)
        remove.add_argument(flag, dest=ident, required=True, help="Exact saved ID from this home's activity")
        change = write(parent, "set", description, f"{noun} set {scope} {example}", MANUAL)
        change.add_argument(flag, dest=ident, help="Exact ID from activity for full replacement. Omit to add")
        change.add_argument("--source", required=noun=="disbursement", help="Citation, required for tax or insurance bills")
        if noun != "disbursement":
            change.add_argument("--review", choices=("pending","confirmed","needs-review"), default="pending",
                                help="Review status, defaults to pending")
        if noun != "payment":
            change.add_argument("--date", required=True, help="Project start or actual bill payment date, YYYY-MM-DD")
            change.add_argument("--kind", choices=COSTS if noun=="project" else ("county-tax","insurance"),
                                required=True, help="Classification of this record")
        if noun == "project":
            change.add_argument("--name", required=True, help="Project name")
            change.add_argument("--cost", type=int, help="Documented cost, separate from linked cash in minor units")
            change.add_argument("--in-service", dest="inService", help="Known placed-in-service date, YYYY-MM-DD")
            continue
        change.add_argument("--amount", type=int, required=True, help="Allocation or escrow payout in positive minor units")
        change.add_argument("--payee", required=noun=="disbursement", help="Actual recipient of a bill")
        change.add_argument("--period", required=noun=="disbursement", help="Tax year or coverage period for a bill")
        change.add_argument("--reference", required=noun=="disbursement", help="Unique tax or insurance bill or installment ID")
        if noun == "payment":
            change.add_argument("--transaction-id", dest="transactionId", required=True, help="Posted ID from candidates")
            change.add_argument("--line", dest="lines", action="append", type=component, required=True,
                help="Repeat KIND=AMOUNT[:LABEL] to reconcile --amount. Available kinds include " + ", ".join(LINES))
            change.add_argument("--project-id", dest="projectId", help="Link expenses or their refunds to a project from activity. Rent stays separate")
            change.add_argument("--refund-of", dest="refundOf", help="Original payment ID for an opposite posting. A refund cannot have refunds of its own")
            change.add_argument("--confirm", help="Exact data.review.confirm from the reviewed --dry-run")

    docs = group("document", "Attach, list, download or unlink private supporting PDFs")
    read(docs, "list", "List this home's document metadata and the exact linked records", "document list " + target)
    get = read(docs, "download", "Save one private PDF to a new path or use --output - for PDF-only stdout. Refuses an interactive terminal. Redirect privately without overwriting. Never log or merge stderr with PDF output",
               f"document download {target} --document-id DOC_ID --output ./maple-copy.pdf")
    get.add_argument("--document-id", dest="documentId", required=True, help="Exact ID from document list")
    get.add_argument("--output", required=True, help="New local PDF path or - for a verified binary stream to a noninteractive destination")
    unlink = write(docs, "unlink", "Remove one saved PDF and retain event metadata",
                   f"document unlink {scope} --document-id DOC_ID", MANUAL)
    unlink.add_argument("--document-id", dest="documentId", required=True, help="ID from document list")
    attach = write(docs, "attach", "Attach one PDF up to 5 MiB without extracting text",
        f"document attach {scope} --target project --target-id PROJECT_ID --kind invoice --file ./practice.pdf", MANUAL)
    attach.add_argument("--target", dest="record_type", choices=("property","project","payment","disbursement"), required=True,
                        help="Type of record to receive this PDF")
    attach.add_argument("--target-id", dest="targetId", required=True, help="Home ID or record ID from this property's activity")
    attach.add_argument("--kind", required=True, choices="mortgage escrow 1098 county-bill county-receipt insurance closing invoice other".split(),
                        help="Document classification")
    attach.add_argument("--file", required=True, help="Local PDF path or - for a binary stream on stdin")


def upload(connection, prefix, args, params, exchange, error):
    limit = 5 * 1024 * 1024
    try:
        if args.file == "-":
            raw = sys.stdin.buffer.read(limit + 1)
        else:
            with Path(args.file).open("rb") as src:
                raw = src.read(limit + 1)
    except OSError:
        raise error("Cannot open the specified PDF.") from None
    if not raw.startswith(b"%PDF-") or len(raw) > limit:
        raise error("Choose a PDF no larger than 5 MiB.")
    filename = "document.pdf" if args.file == "-" else Path(args.file).name
    fields = {**params, "filename":filename, "target":args.record_type}
    meta = {"revision": args.revision, "parameters": fields, "preview": args.dry_run}
    header = base64.b64encode(json.dumps(meta).encode()).decode("ascii")
    return exchange(connection, "PUT", prefix + "/property/evidence", content=raw, ledger_errors=True,
        headers={"Content-Type":"application/pdf", "X-WHAB-Property":header})


def download(connection, identifier, prefix, args, params, exchange, error):
    from whab.plugins import receipt_media_type

    if args.output == "-" and (sys.stdout.isatty() or not hasattr(sys.stdout, "buffer")):
        raise error("Refusing PDF output to a terminal. Redirect stdout to a private binary destination.")
    result = checked(exchange(connection, "GET", prefix + "/property/evidence",
                              params=params, ledger_errors=True), identifier, error)
    try:
        raw = base64.b64decode(result["data"].pop("pdf"), validate=True)
        metadata = result["data"]["document"]
        if (metadata["documentId"] != args.documentId or not raw.startswith(b"%PDF-")
                or len(raw) > 5 * 1024 * 1024 or len(raw) != metadata["size"]
                or sha256(raw).hexdigest() != metadata["digest"]):
            raise ValueError()
        receipt_media_type(raw)  # Structural validation before writing any output.
    except (ValueError, KeyError, TypeError, AttributeError):
        raise error("Invalid PDF response. Nothing saved.") from None
    if args.output == "-":
        return raw
    try:
        with open(args.output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            try:
                output.write(raw)
                output.flush()
            except OSError:
                Path(args.output).unlink(missing_ok=True)
                raise
    except OSError:
        raise error("Choose a new writable output path. Existing files are never overwritten.") from None
    return result
