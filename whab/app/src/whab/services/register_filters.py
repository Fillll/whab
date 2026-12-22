"""Optional saved-value predicates over a currency-scoped register."""

from dataclasses import dataclass

from whab.domain.categories import category_group_id


@dataclass(frozen=True)
class RegisterFilters:
    categories: frozenset[str]
    groups: frozenset[str]
    uncategorized: bool
    no_categories: bool
    payees: frozenset[str]
    except_payees: frozenset[str]
    no_payees: bool
    memo: str
    minimum: int | None
    maximum: int | None
    receipt_ids: frozenset[str]
    with_receipt: bool | None

    def wire(self):
        """Only saved-value predicates cross the optional storage boundary."""
        return {
            "none": self.no_categories or self.no_payees,
            "categories": sorted(self.categories), "groups": sorted(self.groups),
            "uncategorized": self.uncategorized,
            "payees": sorted(self.payees), "exceptPayees": sorted(self.except_payees),
            "memo": self.memo, "minimum": self.minimum, "maximum": self.maximum,
            "receipts": None if self.with_receipt is None else {
                "ids": sorted(self.receipt_ids), "exclude": not self.with_receipt,
            },
        }

    def select(self, rows, categories):
        """Combine columns by intersection, before totals, ordering and paging."""
        if self.no_categories or self.no_payees:
            return []
        selected = set(self.categories)
        if self.groups:
            selected.update(
                item["id"] for item in categories
                if (item.get("parentId") or category_group_id(item["group"])) in self.groups
            )
        if self.uncategorized:
            selected.add(None)
        # An unknown or now-empty group must still restrict the selection.
        by_category = bool(selected or self.groups)
        return [
            row for row in rows
            if (not by_category or row["categoryId"] in selected)
            and (not self.payees or row["merchant"] in self.payees)
            and row["merchant"] not in self.except_payees
            and (not self.memo or self.memo in row["note"].casefold())
            and (self.minimum is None or -row["amount"] >= self.minimum)
            and (self.maximum is None or -row["amount"] <= self.maximum)
            and (self.with_receipt is None or (row["id"] in self.receipt_ids) == self.with_receipt)
        ]
