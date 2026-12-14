"""Read-only proof of storage authority and encrypted shared connections."""

import base64
import json
import re
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from whab.budgets.aliases import RouteAliases
from whab.budgets.storage_runtime import StorageLocations
from whab.plugins import BudgetContext, StorageContext, load_plugins
from whab.plugins.bank_crypto import BankCipher
from whab.plugins.configuration import read_selection
from whab.plugins.sdk import valid_plugin_name
from whab.plugins.storage import open_storage
from whab.plugins.storage_transfer import read_evidence
from whab.services.bank_connections import REFERENCE, BankConnections
from whab.services.bank_jobs import BankJobs
from whab.storage.bank import BankStore

from .archive import require
from .identities import budget_scope, validate_journals
from .selection import ENVS, configuration


def bank_registry(home, env, cipher):
    registry = BankConnections(home, env, cipher)
    profiles = {}
    for path in registry.directory.glob("*-profiles.json"):
        provider = path.name.removesuffix("-profiles.json")
        require(valid_plugin_name(provider) and path.stat().st_size <= 2 * 1024 * 1024, "profile")
        rows = json.loads(path.read_bytes())
        require(type(rows) is dict and len(rows) <= 100, "profile")
        for identifier, row in rows.items():
            require(
                valid_plugin_name(identifier)
                and row.keys() == {"principal", "sealed"}
                and re.fullmatch("[0-9a-f]{64}", row["principal"]),
                "profile",
            )
            aad = json.dumps(["bank-profile-v1", provider, env, identifier]).encode()
            config = json.loads(cipher.open(base64.b64decode(row["sealed"], validate=True), aad))
            require(
                type(config) is dict and all(type(v) is str for v in config.values()), "profile"
            )
            profiles[provider, identifier] = row["principal"]
    records = registry.read_locked_records()
    for row in records.values():
        if row["token"] is not None:
            cipher.decrypt_token(row["token"], registry._aad(row["provider"], row["itemId"]))
        else:
            require(row["status"] == "disconnected", "bank_token")
        if row["profilePrincipal"] is not None:
            require(
                profiles.get((row["provider"], row["profileId"])) == row["profilePrincipal"],
                "profile",
            )
    return registry, records


def validate_items(backend, budget, registry, records, attachments):
    for provider in {item.get("provider", "plaid") for item in backend.items()}:
        store = BankStore(backend, provider)
        for summary in store.items():
            item = store.get_item(summary["id"])
            if item["token"].startswith(REFERENCE):
                identity = registry.identity(provider, item["id"])
                require(
                    item["token"] == REFERENCE + identity
                    and identity in records
                    and budget in records[identity]["attachments"],
                    "bank_reference",
                )
                attachments.add((identity, budget))
            else:
                # Pending local adoption must still have the exact original key.
                registry.cipher.decrypt_token(item["token"], store.item_identity(item["id"]))


def inspect(home, files, locks, *, rebind=False):
    config, _ = configuration(home)
    key = config["TOKEN_ENCRYPTION_KEY"]
    cipher = BankCipher(key)
    read_selection(home)
    journals = validate_journals(home, files, locks, cipher, rebind=rebind)
    banks = {env: bank_registry(home, env, cipher) for env in ENVS}
    scopes = set()
    authorities = {}
    attachments = defaultdict(set)
    instances = {}
    descriptors = {}
    for env in ENVS:
        BankJobs(home, env, None, None)
        RouteAliases(home / "budgets" / f"routes-{env}.json")
    for name in files:
        path = Path(name)
        if (
            path.name in ("instances.json", "authority.json")
            and path.parent.name == "storage-authority"
        ):
            budget, env, _ = budget_scope(path)
            parent = home / path.parent.parent
            state = json.loads((parent / "storage-authority/instances.json").read_bytes())
            env = env or state["environment"]
            require(env in ENVS, "scope")
            locations = StorageLocations(parent, budget, env)
            locations.selected()
            require(
                state["key_binding"] == locations.key_binding(state["key_reference"], key),
                "key_binding",
            )
            for instance, entry in state["instances"].items():
                authorities[instance] = (locations.home(entry), entry["plugin_id"])
        if path.parent.name != "data":
            continue
        match = re.fullmatch(r"(.+)-(sandbox|production)\.(sqlite|json)", path.name)
        if not match or (match[3] == "json" and match[1] != "whab"):
            continue
        env, plugin = match[2], match[3]
        budget, expected_env, _ = budget_scope(path)
        require(expected_env in (None, env), "scope")
        directory = home / path.parent.parent
        if plugin not in descriptors:
            descriptors[plugin] = load_plugins((plugin,)).storage_plugin(plugin)
        descriptor = descriptors[plugin]
        context = StorageContext(
            directory, env, {}, BudgetContext(budget, {}, {}, None), read_only=True
        )
        with closing(open_storage(descriptor, context)) as backend:
            evidence = backend.commit_evidence()
            require(
                evidence.budget_id == budget
                and evidence.environment == env
                and evidence.instance_id not in instances,
                "native_identity",
            )
            instances[evidence.instance_id] = (directory, plugin, evidence)
            if evidence.role == "primary":
                require((budget, env) not in scopes, "multiple_primaries")
                scopes.add((budget, env))
                if budget != "default":
                    BankJobs(home / "budgets" / budget / env, env, None, None)
                validate_items(backend, budget, *banks[env], attachments[env])
    require(scopes, "no_native_budgets")
    for env in ENVS:
        index = home / "budgets" / f"index-{env}.json"
        if index.exists():
            for row in json.loads(index.read_bytes()):
                require((row["id"], env) in scopes, "missing_native")
    for name in files:
        if name.startswith("budgets/") and name.endswith("/source.json"):
            budget, env, _ = budget_scope(Path(name))
            require((budget, env) in scopes, "missing_native")
    for instance, location in authorities.items():
        require(instance in instances and instances[instance][:2] == location, "instance_binding")
    for name, journal in journals.items():
        scope = journal["scope"]
        if name.endswith("/storage-writer.json"):
            directory = (home / name).parents[4]
            require(
                any(
                    parent == directory
                    and plugin == scope["plugin_id"]
                    and evidence.environment == scope["environment"]
                    and evidence.budget_id == scope["budget_id"]
                    for parent, plugin, evidence in instances.values()
                ),
                "worker_binding",
            )
        if name.endswith("/storage-intents.json"):
            _, plugin, current = instances[scope["instance_id"]]
            require(
                plugin == scope["plugin_id"]
                and current.environment == scope["environment"]
                and current.budget_id == scope["budget_id"],
                "instance_binding",
            )
            require(
                all(
                    current.generation > read_evidence(r["before"]).generation
                    for r in journal["body"]["completed"]
                ),
                "stale_native",
            )
    for env, (_, records) in banks.items():
        for identity, row in records.items():
            require((row["ownerBudgetId"], env) in scopes, "bank_owner")
            for budget, status in row["attachments"].items():
                if status == "attached":
                    require((identity, budget) in attachments[env], "bank_attachment")
    return {"ledgers": len(instances), "journals": len(journals)}
