"""Merchant artwork uses host-provided local routes without hiding payee details."""

import re

from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.requests import Request
from whab_plugin_web.plugin import resources
from whab_plugin_web.views import build_context

LOGO_PATH = "/api/plugins/plaid/merchant-logos/fictional-merchant"


def render_transactions(transactions, **extra):
    data = {
        "categories": [], "budget": [], "accounts": [],
        "trend": [{"month": "2026-10", "spent": 0}],
        "summary": {"spent": 0}, "transactions": transactions,
    }
    context = build_context(
        data, {}, [], workspace="personal", page="transactions", month="2026-10"
    )
    request = Request({"type": "http", "scheme": "https", "server": ("localhost", 5173),
                       "path": "/budgets/home/transactions/2026-10/usd", "query_string": b"", "headers": []})
    context.update(request=request, register=context["transaction_window"](transactions, request))
    environment = Environment(
        loader=FileSystemLoader(resources / "templates"), autoescape=select_autoescape()
    )
    return environment.get_template("transactions.html").render(**(context | extra))


def transaction(identifier="purchase", **changes):
    return {
        "id": identifier, "accountId": "fixture", "date": "2026-10-01",
        "merchant": "Fictional Market", "note": "Groceries for dinner", "amount": 1500,
        "categoryId": None, "pending": False, "reviewed": False, "source": "plaid",
        **changes,
    }


def test_merchant_artwork_keeps_initial_until_loaded_and_preserves_payee_details():
    text = render_transactions(
        [transaction(pending=True)], merchant_logos={"purchase": LOGO_PATH}
    )
    images = re.findall(r"<img\b[^>]*\bdata-merchant-logo\b[^>]*>", text)
    assert len(images) == 1
    image = images[0]
    assert f'data-logo-src="{LOGO_PATH}"' in image
    assert re.search(r"\ssrc=", image) is None
    assert all(attribute in image for attribute in (
        'alt=""', 'width="18"', 'height="18"', 'decoding="async"', " hidden",
    ))
    assert "onerror=" not in image and "onload=" not in image
    # Observation uses the fallback wrapper because the decorative image starts hidden.
    assert 'loading="lazy"' not in image
    assert '<span class="merchant-mark" aria-hidden="true"><span>F</span>' in text
    assert "<strong>Fictional Market</strong>" in text
    assert 'aria-label="Memo for Fictional Market"' in text
    assert "Groceries for dinner</textarea>" in text and 'aria-label="Pending"' in text
    assert 'data-payee="fictional market groceries for dinner"' in text
    assert 'aria-label="Reviewed: Fictional Market"' in text


def test_missing_merchant_artwork_keeps_text_only_and_ignores_raw_provider_values():
    transactions = [
        transaction(merchantLogo="https://untrusted.example/artwork.png"),
        transaction("manual", merchant="Manual market", source="manual"),
    ]
    for extra in ({}, {"merchant_logos": {}}):
        text = render_transactions(transactions, **extra)
        assert "data-merchant-logo" not in text and 'class="merchant-mark"' not in text
        assert "untrusted.example" not in text
        assert "<strong>Fictional Market</strong>" in text
        assert "<strong>Manual market</strong>" in text and 'aria-label="Memo for Manual market"' in text


def test_artwork_and_payee_content_remain_escaped():
    identifier = 'purchase" onmouseover="bad'
    text = render_transactions(
        [transaction(identifier, merchant='<script>bad</script>', note='<img src="bad">')],
        merchant_logos={identifier: LOGO_PATH + '?label="bad"&size=28'},
    )
    assert '<script>bad</script>' not in text and '<img src="bad">' not in text
    assert '<strong>&lt;script&gt;bad&lt;/script&gt;</strong>' in text
    assert '&lt;img src=&#34;bad&#34;&gt;' in text
    assert '<span class="merchant-mark" aria-hidden="true"><span>&lt;</span>' in text
    assert f'data-logo-src="{LOGO_PATH}?label=&#34;bad&#34;&amp;size=28"' in text
    assert ' onmouseover="bad' not in text
    assert 'data-transaction-id="purchase&#34; onmouseover=&#34;bad"' in text


def test_date_history_leaves_pending_and_transfer_status_with_payee_and_skips_household_demo():
    records = [
        transaction(pending=True),
        transaction("transfer", isTransfer=True, transferPeerId="peer", merchant="Second & Third"),
    ]
    for household in (False, True):
        text = render_transactions(records, household=household, merchant_logos={"transfer": LOGO_PATH})
        draft, *rows = text.split('<tr class="transaction-row"')
        assert "data-audit-open" not in draft
        assert len(rows) == 2
        for row, marker, name in zip(rows, ("Pending", "Transfer"), ("Fictional Market", "Second &amp; Third"), strict=True):
            date = re.search(r'<td class="date-cell">(.*?)</td>', row, re.S)[1]
            payee = re.search(r'<td class="transaction-payee-cell".*?>(.*?)</td>', row, re.S)[1]
            assert 'data-transaction-detail="date"' not in date and 'data-audit-open' not in payee
            assert row.count('data-audit-open') == 1 and 'data-audit-open' in date
            assert f'aria-label="Transaction history for {name}"' in date and 'aria-haspopup="dialog"' in date
            assert f'aria-label="{marker}"' in payee and f"<strong>{name}</strong>" in payee
            assert ("data-transfer-unmatch" in payee) == (marker == "Transfer")
            if marker == "Transfer":
                assert "data-merchant-logo" in payee and f'aria-label="Unmatch transfer for {name}"' in payee
    assert "data-audit-open" not in render_transactions(records, household=True, workspace="demo")
    assert render_transactions(records, household=False, workspace="demo").count("data-audit-open") == 2
