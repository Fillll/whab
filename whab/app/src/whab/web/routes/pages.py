"""Server-rendered pages and public connection status."""

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.concurrency import iterate_in_threadpool

from whab import __version__
from whab.domain.accounts import account_summary
from whab.domain.budget import register_activity, select_currency
from whab.domain.dates import current_month
from whab.domain.errors import StoreError
from whab.plugins import PluginDescription, PluginError
from whab.plugins.on_demand import report_batch
from whab.plugins.sdk import valid_merchant_logo_key
from whab.services.ledger import LedgerService
from whab.services.transaction_tags import FILTERS, filtered_insights
from whab.web.cash_flow import cash_flow_snapshot, current_gallery_view
from whab.web.category_spending import category_preview, category_spending
from whab.web.daily_insight import daily_insight_snapshot
from whab.web.household_logos import HouseholdLogos
from whab.web.household_subscriptions import manual_subscriptions
from whab.web.insight_options import insight_selections, visual_insight_snapshot
from whab.web.navigation import PAGES, budget_key, page_url
from whab.web.payee_spending import payee_spending
from whab.web.plugin_snapshot import build_snapshot, prior_calendar_previews
from whab.web.properties import properties, property_router
from whab.web.schemas import valid_month
from whab.web.spending_overview import overview_preview, spending_overview
from whab.web.transaction_filters import REPEATED_COLUMNS, register_columns, transaction_period


def create_router(
    store, banks, bank_stores, plugins, templates, environment, ui, plugin_manager=None,
    budget_name="My budget", service=None, preferences=None, household=False, household_demo=False, receipts=None,
):
    router = APIRouter()

    def bank_items(owner, cache):
        if owner not in cache:
            cache[owner] = bank_stores[owner].items()
        return cache[owner]

    def public_status(items_cache=None):
        # Preserve the original status response without constructing a disabled plugin.
        from whab.web.bank_status import public_bank_status

        bank = banks.get("plaid")
        items = bank_items("plaid", {} if items_cache is None else items_cache) if bank else []
        status = public_bank_status(bank, environment)
        return {**status, "plaidConfigured": status["configured"], "connectedItems": len(items)}

    @router.get("/api/status")
    def status():
        return public_status()

    if ui is None:
        return router

    service = service if service is not None else LedgerService(store, lock=getattr(store, "lock", None))

    if not household_demo:
        router.include_router(property_router(service))
    if household:
        subscriptions = None if household_demo else manual_subscriptions(service)
        if subscriptions is not None:
            router.include_router(subscriptions)
        artwork = HouseholdLogos(service, plugins)
        router.add_api_route("/api/artwork/{token}", artwork.image, methods=["GET"])

    @router.get("/")
    def landing(request: Request):
        if not getattr(ui, "available", True):
            raise HTTPException(404, "A visual interface is unavailable.")
        if any(key in request.query_params for key in ("page", "workspace", "month", "currency")):
            raise HTTPException(400, "Open a canonical /budgets/ address.")
        routing = request.scope.get("whab.routing")
        personal_key = routing.route_key(service.budget_id) if routing else budget_key(service.budget_id)
        key = personal_key if service.budget_id != "default" or request.cookies.get("whab-budget") else "demo"
        target = page_url(key, currency=preferences.read("demo" if key == "demo" else "personal")["defaultCurrency"] if preferences else "USD")
        if "oauth_state_id" in request.query_params:
            if not any(p.id == "plaid" and p.bank_ui for p in plugins.bank_plugins()):
                raise HTTPException(400, "Bank OAuth continuation is unavailable.")
            # Provider state is opaque and case-sensitive, unlike routing values.
            prefix = "/budgets/" + budget_key(service.budget_id)
            return HTMLResponse(
                '<!doctype html><html lang="en"><meta charset="utf-8">'
                '<title>Continue bank connection</title>'
                '<p id="oauth-status">Returning to the budget that started this connection…</p>'
                f'<script src="{prefix}/banks/plaid/{plugins.bank_identity("plaid")}/static/oauth.js"></script></html>'
            )
        return RedirectResponse(target, status_code=303)

    @router.get("/budgets/{key}/{account_slug}/transactions/{month_token}", response_class=HTMLResponse)
    @router.get("/budgets/{key}/{account_slug}/transactions/{month_token}/{currency}", response_class=HTMLResponse)
    def account_index(
        request: Request, key: str, account_slug: str, month_token: str, currency: str = "USD",
        category: str | None = None, account: str | None = None, all_dates: bool = False,
        accounts: list[str] | None = Query(default=None), period: str | None = None,
        start_date: str | None = None, end_date: str | None = None,
        review: Literal["all", "needs-review", "reviewed"] = "all",
    ):
        return index(request, key, "transactions", month_token, currency,
                     category=category, account=account, all_dates=all_dates, accounts=accounts,
                     period=period, start_date=start_date, end_date=end_date, review=review)

    @router.get("/budgets/{key}/accounts", response_class=HTMLResponse)
    def accounts_index(request: Request, key: str):
        return index(request, key, "accounts", accounts=None)

    @router.get("/budgets/{key}/transactions/{month_token}", response_class=HTMLResponse)
    @router.get("/budgets/{key}/{page}/{month_token}/{currency}", response_class=HTMLResponse)
    def index(
        request: Request,
        key: str,
        page: str = "transactions",
        month_token: str = "current-month",
        currency: str = "USD",
        category: str | None = None,
        account: str | None = None,
        all_dates: bool = False,
        accounts: list[str] | None = Query(default=None),
        period: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        review: Literal["all", "needs-review", "reviewed"] = "all",
    ):
        if not getattr(ui, "available", True):
            raise HTTPException(404, "A visual interface is unavailable.")
        if household and page == "subscriptions" and subscriptions is None:
            raise HTTPException(404, "Workspace page not found.")
        if page not in PAGES and page not in ui.workspace_pages:
            raise HTTPException(404, "Workspace page not found.")
        if any(name in request.query_params for name in ("page", "workspace", "month", "currency")):
            raise HTTPException(400, "Routing values belong in the address path.")
        workspace = request.scope.get("whab.workspace", "demo" if key == "demo" else "personal")
        identifier = "demo" if workspace == "demo" else service.budget_id
        key = request.scope.get("whab.budget_key", key)
        if page == "accounts":
            # Account management spans all dates/currencies. Legacy path tokens
            # remain accepted, but never filter this view or its canonical URL.
            month_token = "current-month"
            currency = preferences.read(workspace)["defaultCurrency"] if preferences else "USD"
        month = current_month() if month_token == "current-month" else month_token
        currency = currency.upper()
        try:
            valid_month(month)
        except ValueError as error:
            raise HTTPException(400, "Invalid month") from error
        def load(data=None):
            return selected_page(
                request, key, page, month_token, month, currency, workspace, identifier, data,
                category=category, account=account, accounts=accounts, all_dates=all_dates,
                period=period, start_date=start_date, end_date=end_date, review=review,
            )

        if (page == "insights" and not request.query_params
                and request.headers.get("X-WHAB-Page-Fragment") == "1"
                and request.headers.get("X-WHAB-Insights-Stream") == "1"):
            return gallery_response(service, load, identifier, workspace, month, currency, getattr(ui, "generation", None))
        return load()

    def selected_page(request, key, page, month_token, month, currency, workspace, identifier, data, *,
                      category, account, accounts, all_dates, period, start_date, end_date, review):
        routing = request.scope.get("whab.routing")
        logo_revision = service.revision if household else None
        all_accounts = service.accounts(workspace)
        account_slugs = routing.account_slugs(identifier, workspace, all_accounts) if routing else {}
        account_slug = request.path_params.get("account_slug")
        if account_slug is not None:
            resolved = routing.resolve_account_slug(identifier, workspace, account_slug) if routing else None
            if resolved is None:
                raise HTTPException(404, "Account address not found")
            if account is not None and account != resolved:
                raise HTTPException(400, "Account does not match this address")
            account = resolved
        tag_index = selection = None
        report = request.query_params.get("insight_report")
        if service.tags and (page == "transactions" or page == "insights" and report):
            tag_index = service.tags.index(workspace)
            selection = tag_index.select(request.query_params)
        selected_ids = None
        transaction_range = None
        if page == "transactions":
            if accounts is not None:
                selected_ids = list(dict.fromkeys(accounts))
                allowed = {row["id"] for row in all_accounts if row.get("currency", "USD") == currency}
                if any(identifier not in allowed for identifier in selected_ids):
                    raise HTTPException(400, "Account selection is not available for this currency")
                if account_slug is not None and selected_ids != [account]:
                    raise HTTPException(400, "Account selection does not match this address")
                account = selected_ids[0] if len(selected_ids) == 1 else None
            try:
                transaction_range = transaction_period(month, month_token, period, start_date, end_date, all_dates)
            except ValueError as error:
                raise HTTPException(400, str(error)) from error
            month = transaction_range.month
        transaction_all_dates = transaction_range is not None and transaction_range.start is None and transaction_range.end is None
        if page == "transactions" and ui.transaction_page_size:
            columns = register_columns(request.query_params, currency, receipts, workspace)
            if (request.headers.get("X-WHAB-Page-Fragment") != "1"
                    and request.headers.get("X-WHAB-Transactions-Fragment") == "payees"):
                # The picker is lazy. It spans the complete account and date scope,
                # independent of other column selections and the mounted window.
                if account is not None and not any(
                    row["id"] == account and row.get("currency", "USD") == currency for row in all_accounts
                ):
                    raise HTTPException(404, "Account not found for this currency")
                names = service.transaction_payees(
                    workspace, transaction_range.query_month, currency, account, account_ids=selected_ids,
                    start_date=transaction_range.start, end_date=transaction_range.end,
                )
                return JSONResponse(
                    {"payees": names},
                    headers={"Cache-Control": "no-store", "Vary": "X-WHAB-Page-Fragment, X-WHAB-Transactions-Fragment"},
                )
            try:
                requested_page = max(1, int(request.query_params.get("tx_page", "1")))
            except ValueError:
                requested_page = 1
            # A live register can stream smaller batches. Direct links keep
            # their original page offsets and the UI still sets the upper bound.
            page_size = ui.transaction_page_size
            requested_size = request.headers.get("X-WHAB-Transactions-Page-Size", "")
            if (request.headers.get("X-WHAB-Page-Fragment") == "1"
                    or request.headers.get("X-WHAB-Transactions-Fragment") == "1"):
                if len(requested_size) <= 4 and requested_size.isdecimal() and 0 < int(requested_size) < page_size:
                    page_size = int(requested_size)
            data = service.transaction_page(
                workspace, transaction_range.query_month, currency, account,
                account_ids=selected_ids, start_date=transaction_range.start, end_date=transaction_range.end,
                search=request.query_params.get("q", ""), review=review,
                page=requested_page, page_size=page_size,
                sort=request.query_params.getlist("sort"),
                columns=columns, tag_index=tag_index,
                **({"tag_selection": selection} if selection else {}),
            )
            if page_size != ui.transaction_page_size:
                data["transactionPage"]["streamSize"] = page_size
        elif page == "transactions" and ui.lightweight_transactions:
            data = service.transaction_register(
                workspace, transaction_range.query_month, currency, account,
                account_ids=selected_ids, start_date=transaction_range.start, end_date=transaction_range.end,
            )
        elif page == "accounts" and ui.lightweight_accounts:
            data = service.account_overview(workspace, month, currency)
        elif page == "budget" and ui.lightweight_budget:
            data = planner_view(service, workspace, month, currency, ui.budget_months, request.query_params.get("months"))
        elif page == "budget" and ui.budget_months > 1:
            periods = [
                select_currency(period, currency)
                for period in service.workspace_periods(workspace, month, ui.budget_months)
            ]
            data = {**periods[0], "periods": periods}
        elif data is None:
            if page == "insights" and report == "categories" and ui.lightweight_category_report:
                data = service.category_report_metadata(workspace, month, currency, selection)
            if data is None:
                data = select_currency(service.workspace(workspace, month), currency)
        data = {**data, "allAccounts": all_accounts,
                "viewPreferences": preferences.read(workspace) if preferences else {"defaultCurrency": "USD"}}
        if page == "accounts":
            data["accountSummariesByCurrency"] = {
                code: account_summary([row for row in all_accounts if row.get("currency", "USD") == code])
                for code in sorted({row.get("currency", "USD") for row in all_accounts})}
        selected_account = next((row for row in data["accounts"] if row["id"] == account), None)
        if account_slug is not None and selected_account is None:
            raise HTTPException(404, "Account address not found for this currency")
        if page == "transactions" and not (ui.lightweight_transactions or ui.transaction_page_size):
            account_ids = {row["id"] for row in data["accounts"]}
            rows = service.transactions(workspace, transaction_range.query_month)
            data = {**data, "transactions": [
                row for row in rows if row["accountId"] in account_ids
                and (selected_ids is None or row["accountId"] in selected_ids)
                and (selected_ids is not None or selected_account is None or row["accountId"] == account)
                and (transaction_range.start is None or row["date"] >= transaction_range.start)
                and (transaction_range.end is None or row["date"] <= transaction_range.end)
            ]}
        if page == "transactions" and selected_ids is None:
            selected_ids = [selected_account["id"]] if selected_account else []
        insight_reader = service
        if page == "insights" and selection:
            data, insight_reader = filtered_insights(service, data, selection)
        if tag_index and page == "transactions":
            if selection and not ui.transaction_page_size:
                data["transactions"] = [row for row in data["transactions"] if selection.matches(row)]
            tag_index.annotate(data["transactions"])
            for row in data["transactions"]:
                row["tags"].sort(key=lambda tag: tag["name"].casefold())
        category_suggestions = service.category_suggestions(workspace, data.get("transactions")) if page == "transactions" else {}
        request_bank_items = {}
        status = public_status({}) if household else public_status(request_bank_items)
        try:
            context = ui.build_context(
                data,
                status,
                [],
                workspace=workspace,
                page=page,
                month=month,
                selected=category,
            )
            if type(context) is not dict:
                raise ValueError("UI context must be a dictionary")
        except Exception:
            raise PluginError(
                "The selected user interface could not render this page.", code="ui_render_failed"
            ) from None
        personal_key = request.scope.get("whab.personal_key", budget_key(service.budget_id))
        asset_prefix = f"/budgets/{'demo' if workspace == 'demo' else budget_key(service.budget_id)}"
        api_prefix = asset_prefix + "/api"

        def url(next_page=page, **overrides):
            target_workspace = overrides.pop("workspace", workspace)
            target_key = key if target_workspace == workspace else ("demo" if target_workspace == "demo" else personal_key)
            target_currency = overrides.pop("currency", data["viewPreferences"]["defaultCurrency"] if next_page == "budget" and page != "budget" else currency)
            target_account = overrides.pop("account", None)
            target_slug = account_slugs.get(target_account) if target_workspace == workspace and next_page == "transactions" else None
            if target_account is not None and target_slug is None:
                overrides["account"] = target_account
            return page_url(
                target_key, next_page, overrides.pop("month", month_token),
                target_currency, account_slug=target_slug, **overrides,
            )

        if page == "accounts":
            selection = request.query_params.get("properties")
            if selection == "new" and request.scope.get("whab.read_only"):
                raise HTTPException(403, "Adding a home requires budget editing permission.")
            context.update(properties(service, selection, workspace, request.query_params.get('property_action'),
                                      request.query_params.get('property_year')))
        context["category_suggestions"] = category_suggestions
        context["url"] = url
        context["asset_prefix"] = asset_prefix
        ui_generation = getattr(ui, "generation", None)
        context["ui_asset_prefix"] = asset_prefix + "/ui/" + ui_generation if ui_generation else asset_prefix
        context["api_prefix"] = api_prefix
        canonical_filters = dict(request.query_params)
        if tag_index:
            context.setdefault("client_context", {}).update(
                transactionTags=list(tag_index.definitions.values()), subscriptionTags=tag_index.enabled,
                tagSelections={key: request.query_params.getlist(key) for key in FILTERS if key in request.query_params},
            )
            for name in FILTERS:
                if name in request.query_params:
                    canonical_filters[name] = request.query_params.getlist(name)
        for name in ("sort", *REPEATED_COLUMNS):
            if name in request.query_params:
                canonical_filters[name] = request.query_params.getlist(name)
        if page == "insights":
            canonical_filters.update(insight_selections(request.query_params))
            if not report and request.query_params.get("return_report"):
                for name in FILTERS:
                    if name in request.query_params:
                        canonical_filters[name] = request.query_params.getlist(name)
        canonical_filters.pop("account", None)
        canonical_filters.pop("accounts", None)
        if selected_ids and len(selected_ids) > 1:
            canonical_filters["accounts"] = selected_ids
        canonical_url = page_url(
            key, page, month_token, currency,
            account_slug=account_slugs.get(selected_account["id"]) if selected_account and page == "transactions" else None,
            **canonical_filters,
        )
        context.setdefault("client_context", {}).update(
            budgetKey=key, budgetUrl=f"/budgets/{key}", apiPrefix=api_prefix,
            budgetId=identifier, budgetAliases=routing.budget_route_keys(identifier) if routing else [key],
            accountSlugs={row["id"]: account_slugs[row["id"]] for row in data["accounts"] if row["id"] in account_slugs},
            selectedAccountId=selected_account["id"] if selected_account and page == "transactions" else None,
            selectedAccountIds=selected_ids or [],
            transactionPeriod=transaction_range.selection if transaction_range else None,
            startDate=transaction_range.start if transaction_range else None,
            endDate=transaction_range.end if transaction_range else None,
            reviewFilter=review,
            bulkReview=service.supports_bulk_review and not request.scope.get("whab.read_only"),
            transactionDetails=service.supports_transaction_details and not request.scope.get("whab.read_only"),
            receiptIndexScoped=True,
            receiptFiltering=bool(page == 'transactions' and receipts and receipts.supported),
            canonicalUrl=canonical_url,
            personalBudgetKey=personal_key, monthToken=month_token, page=page,
            uiGeneration=ui_generation,
        )
        context["_ui_routing"] = {"key": key, "personal_key": personal_key, "workspace": workspace,
                                  "page": page, "month_token": month_token, "currency": currency,
                                  "account_slugs": account_slugs}
        context.update(
            data=data, status=status, workspace=workspace, page=page, month=month,
            version=__version__,
            budget_name="Demo budget" if household_demo else budget_name, budget_id=identifier if household_demo else service.budget_id,
            selected_account=selected_account if page == "transactions" else None,
            transaction_all_dates=transaction_all_dates,
            selected_account_ids=selected_ids or [],
            transaction_period=transaction_range.selection if transaction_range else None,
            transaction_start_date=transaction_range.start if transaction_range else None,
            transaction_end_date=transaction_range.end if transaction_range else None,
            transaction_period_label=transaction_range.label if transaction_range else None,
            transaction_count_period=transaction_range.count_label if transaction_range else None,
            transaction_review_filter=review,
        )
        if household:
            context["client_context"]["household"] = True
            context["client_context"]["readOnly"] = bool(request.scope.get("whab.read_only"))
            identity = request.scope["whab.identity"]
            context["client_context"].update(householdSession=identity.session_id, sessionExpires=identity.expires)
            context.update(access_mode="household", read_only=request.scope.get("whab.read_only", False))
            context.update(
                household=True, bank_panels=[], bank_source_ids=(), plugin_scripts=[], import_panels=[],
                plugins=household_reports(plugins, subscriptions is not None),
                account_logo_provider=None,
                plugin_management={"plugins": [], "restart_required": False, "error": None},
            )
        else:
            if (workspace == "personal" and getattr(routing, "household_accounts", None)
                    and service.budget_id == routing.default_id):
                context["access_mode"] = "local"
            populate_settings(context, plugins, workspace, request_bank_items, asset_prefix)

        def logo_url(kind, provider, key, month=None):
            if household:
                return f"{api_prefix}/artwork/{artwork.register(logo_revision, kind, provider, key, month)}"
            return f"{api_prefix}/plugins/{provider}/{kind}-logos/{key}"

        transactions = data["transactions"] if not household or page == "transactions" else ()
        if household_demo:
            context.update(account_logos={}, merchant_logos={})
        else:
            populate_logos(context, plugins, all_accounts, transactions, logo_url)
        if page == "insights":
            populate_insights(context, request, workspace, data, plugins, insight_reader)
        context.setdefault("plugin_insights", ())
        try:
            response = templates.TemplateResponse(request=request, name="base.html", context=context)
            if ui_generation:
                response.headers["X-WHAB-UI-Generation"] = ui_generation
            vary = ["X-WHAB-Page-Fragment"]
            if page == "insights":
                vary.append("X-WHAB-Insights-Stream")
            if page == "budget":
                vary.append("X-WHAB-Budget-Fragment")
            if page == "transactions":
                vary.extend(("X-WHAB-Transactions-Fragment", "X-WHAB-Transactions-Sidebar",
                             "X-WHAB-Transactions-Page-Size"))
            response.headers["Vary"] = ", ".join(vary)
            if request.headers.get("X-WHAB-Page-Fragment") == "1":
                response.headers["X-WHAB-Page-Fragment"] = "1"
                response.headers["Cache-Control"] = "no-store"
            elif page == "transactions" and request.headers.get("X-WHAB-Transactions-Fragment") in ("1", "summary"):
                response.headers["X-WHAB-Transactions-Fragment"] = request.headers["X-WHAB-Transactions-Fragment"]
                response.headers["Cache-Control"] = "no-store"
            return response
        except Exception:
            raise PluginError(
                "The selected user interface could not render this page.", code="ui_render_failed"
            ) from None

    def populate_settings(context, plugins, workspace, request_bank_items, asset_prefix):
        from whab.web.bank_status import public_bank_status

        context["bank_panels"] = [
            {
                "id": p.id,
                "template": f"banks/{p.id}/{plugins.bank_identity(p.id)}/accounts.html",
                "asset_prefix": f"{asset_prefix}/banks/{p.id}/{plugins.bank_identity(p.id)}/static",
                "status": public_bank_status(banks[p.id], environment),
                "items": bank_items(p.id, request_bank_items) if workspace == "personal" else [],
            }
            for p in plugins.bank_plugins()
            if p.bank_ui and p.id in banks and workspace == "personal"
        ]
        context["bank_source_ids"] = tuple(p.id for p in plugins.bank_plugins())
        context["plugin_scripts"] = [
            f"{asset_prefix}/banks/{p.id}/{plugins.bank_identity(p.id)}/static/connect.js"
            for p in plugins.bank_plugins()
            if p.bank_ui and p.id in banks and workspace == "personal"
        ]
        context["import_panels"] = [
            {
                "template": f"imports/{p.id}/{plugins.parser_identity(p.id)}/accounts.html",
                "id": p.id,
                "parser_identity": plugins.parser_identity(p.id),
                "display_name": p.display_name,
            }
            for p in plugins.file_import_plugins()
            if p.file_import.templates is not None or p.file_import.resources is not None
        ]
        context["plugin_scripts"].extend(
            f"{asset_prefix}/imports/{panel['id']}/{panel['parser_identity']}/static/import.js"
            for panel in context["import_panels"]
        )
        context["plugins"] = plugins.describe()
        context["account_logo_provider"] = plugins.bank_logo_provider()
        context["plugin_management"] = (
            plugin_manager.projection() if plugin_manager is not None else None
        )

    def populate_logos(context, plugins, all_accounts, transactions, logo_url):
        # Resolve public institution text only; fetching is deferred to image requests.
        institution_logos = {
            identity: plugins.bank_logo(identity[0], website=identity[1])
            for identity in dict.fromkeys(
                (account.get("institution", ""), account.get("bankWebsite"))
                for account in all_accounts
            )
        }
        context["account_logos"] = {
            account["id"]: logo_url("bank", *logo)
            for account in all_accounts
            if (logo := institution_logos.get((account.get("institution", ""), account.get("bankWebsite")))) is not None
        }
        merchant_providers = {
            plugin.id for plugin in plugins.descriptors() if plugin.merchant_logos is not None
        }
        context["merchant_logos"] = {
            transaction["id"]: logo_url(
                "merchant", transaction["source"], transaction["merchantLogo"], transaction["date"][:7]
            )
            for transaction in transactions
            if transaction.get("source") in merchant_providers
            and valid_merchant_logo_key(transaction.get("merchantLogo"))
        }

    return router


def planner_view(service, workspace, month, currency, maximum, requested):
    """Send shared account/category metadata once and only the visible months."""
    count = int(requested) if requested in {str(n) for n in range(1, maximum + 1)} else min(maximum, 3)
    return service.planner(workspace, month, count, currency)


def gallery_response(service, load, identifier, workspace, month, currency, ui_generation):
    """Send month activity before projecting history, then the trend and complete gallery."""
    register = service.transaction_register(workspace, month, currency)
    scope = {
        "budgetId": identifier, "workspace": workspace, "month": month, "currency": currency,
        "uiGeneration": ui_generation, "digits": register["currencyMinorUnits"],
    }

    def totals(summary, **extra):
        return JSONResponse({**scope, "spent": str(summary["spent"]), "income": str(summary["income"]), **extra}).body + b"\n"

    first = totals(register_activity(register, month))

    async def frames():
        yield first
        # Debounce only the expensive history pass. An aborted gallery stream
        # can now stop before it occupies the ledger lock needed by the next page.
        await asyncio.sleep(0.3)
        async for frame in iterate_in_threadpool(details()):
            yield frame

    def details():
        # Always replace the initial figures with the gallery projection. A save
        # may have committed between the month-only read and the history read.
        try:
            data = select_currency(service.workspace(workspace, month), currency)
            yield totals(data["summary"], trend=[row["spent"] for row in data.get("trend", ())[-6:]])
            yield JSONResponse({"html": load(data).body.decode("utf-8")}).body + b"\n"
        except (PluginError, StoreError, HTTPException):
            # Headers are already sent. Ask Web to retry as an ordinary page,
            # where the normal exception handlers can return a status code.
            yield b'{"fallback":true}\n'

    headers = {"X-WHAB-Page-Fragment": "1", "X-WHAB-Insights-Stream": "1",
               "Vary": "X-WHAB-Page-Fragment, X-WHAB-Insights-Stream", "Cache-Control": "no-store"}
    if ui_generation:
        headers["X-WHAB-UI-Generation"] = ui_generation
    return StreamingResponse(frames(), media_type="application/x-ndjson", headers=headers)


def household_reports(plugins, subscriptions):
    """Every initial page needs the same navigation and permanent workspace mounts."""
    return tuple(
        PluginDescription(
            id=p.id, display_name=p.display_name, api_version=p.api_version,
            has_insights=p.has_insights, has_export=False, has_bank=False, has_storage=False,
            has_ui=False, kinds=("reporting",),
            capabilities=tuple(c for c in p.capabilities if c.name == "reporting.insights"
                               or (p.id == "subscriptions" and subscriptions and c.name == "subscriptions.insight")),
        )
        for p in plugins.describe() if p.has_insights or (subscriptions and p.id == "subscriptions")
    )


def populate_insights(context, request, workspace, data, plugins, service):
    """Only build the projections and run the hooks required by the requested report."""
    selected_report = request.query_params.get("insight_report")
    query = request.query_params
    filter_report = selected_report or query.get("return_report")
    if filter_report in ("overview", "categories") or (filter_report or "").startswith("plugin:"):
        context["overview_filters"] = {name: query.getlist(name) for name in query if name.startswith("overview_")}
    if selected_report == "categories":
        context["overview_options"], context["category_rows"] = category_spending(
            build_snapshot(workspace, data), query, service,
        )
        return
    if selected_report == "overview":
        context["overview_options"], context["overview_chart"] = spending_overview(
            build_snapshot(workspace, data), data, query, service,
        )
        return
    insight_plugins = tuple(p for p in context["plugins"] if p.has_insights
                            and (not selected_report or selected_report == "plugin:" + p.id))
    if not insight_plugins and selected_report and selected_report != "payees":
        return
    snapshot = build_snapshot(workspace, data)
    versions = {capability.version for plugin in insight_plugins for capability in plugin.capabilities
                if capability.name == "reporting.insights"}
    current = data
    if 6 in versions:
        if not selected_report:
            current = current_gallery_view(snapshot, data, service)
        snapshot, options = cash_flow_snapshot(snapshot, current, query, service, gallery=not selected_report)
        context["cash_options"] = options if selected_report else {
            key: options[key] for key in ("start", "error") if key in options
        }
    if not selected_report or selected_report == "payees":
        options, totals = payee_spending(snapshot, current, query, service, gallery=not selected_report)
        context.update(payee_options=options, payee_totals=totals)
        if filter_report == "payees":
            filters = {name: query.getlist(name) for name in query if name.startswith("payee_")}
            if selected_report:
                filters.setdefault("payee_period", [options["period"]])
            context["overview_filters"] = filters
        if selected_report:
            return
    if versions & {2, 3}:
        snapshot, context["insight_options"] = visual_insight_snapshot(
            snapshot, request.query_params, service, include_contributors=3 in versions,
        )
    if not selected_report:
        context["category_rows"] = category_preview(snapshot, data)
        context["overview_preview"] = overview_preview(snapshot, service, monthly_loaded=bool(versions & {2, 3}))
    if not insight_plugins:
        return
    if 4 in versions:
        snapshot, context["daily_insight_options"] = daily_insight_snapshot(snapshot, request.query_params, service)
    calendar_ids = {plugin.id for plugin in insight_plugins if not selected_report
                    and any(c.name == "reporting.insights" and c.version == 5 for c in plugin.capabilities)}
    with report_batch(calendar_ids):
        context["plugin_insights"] = plugins.insights(snapshot, plugin_ids={plugin.id for plugin in insight_plugins})
        if calendar_ids:
            context["calendar_previews"] = prior_calendar_previews(workspace, data, service, plugins, calendar_ids)
