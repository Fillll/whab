# Move a stopped WHAB installation

Use the same WHAB host build, storage plugins and plugin versions on both sides.
This transfers the complete runtime between local macOS and Linux filesystems, including a replacement disk. For a mixed source and runtime directory, read [Legacy checkout](#legacy-checkout-with-a-runtime-inside-it) before exporting. It is separate from importing an individual budget. Run commands as the single service account. The examples use only a fictional Sandbox. Run from the app environment, outside the home. See `python -m whab offline --help`.

## Before export

1. Stop the launcher, service, timers, native workers and every other writer on both machines. Prevent automatic restart. Keep the destination offline and block egress. Neither a web server nor a provider connection is needed for these commands.
2. Use canonical absolute paths on a private local filesystem. Protect the home and staging parents with mode 0700 and the configuration and key with 0600. Provide space for the encrypted archive, temporary plaintext on private encrypted scratch and an unpublished home. Set TMPDIR to private scratch. Keep executables and plugin virtual environments separate from the data. Use a preinstalled matching application on the destination.
3. Establish an independent protected backup before the move. Never put the home, archive, transfer key, configuration, paths to private files or service logs in source control, issue trackers or chat. Create a fresh random transfer key outside the home. Deliver it separately via a protected channel. It is distinct from WHAB's own keys.
4. Inventory any externally stored primary and copy files. Supply each referenced external file using a separate `--include-budget-file` option on both export commands. It will be relocated under `relocated-budgets` inside the new home. Do not move individual ledgers by hand.

## Rehearse with fictional data

In an existing private test directory on the stopped source, using an unused key path and archive path, run

```sh
umask 077
openssl rand -out /private/tmp/whab-lab/transfer.key 32
python -m whab offline export --environment sandbox --home /private/tmp/whab-lab/source --archive /private/tmp/whab-lab/save --key-file /private/tmp/whab-lab/transfer.key
```

Check the saved budget, native ledger and journal counts against the expected inventory. Repeat the same export with `--apply EXPORT_FINGERPRINT`, substituting that exact preview's fingerprint. The fingerprint binds the archive path and state. Re-preview any change. The host checks both environments, owner locks and journal bindings, storage evidence, referenced budget containers, bank references and encryption before publishing a new authenticated AES-GCM file. It excludes process discovery files under run and any previous transfer receipt. The host lock files may be initialized during preview. All durable environments travel together, without combining their data. The environment option binds the transfer to the same choice at both ends.

Transfer only the sealed archive and separately the key to a private staging directory. On the stopped destination, choose an **absent** final home. Preview exercises unpacking, destination-specific rebinding and validation in private staging. Compare counts before applying.

```sh
python -m whab offline restore --environment sandbox --home /srv/whab-lab/fresh --archive /srv/whab-lab/save --key-file /srv/whab-lab/transfer.key
python -m whab offline restore --environment sandbox --home /srv/whab-lab/fresh --archive /srv/whab-lab/save --key-file /srv/whab-lab/transfer.key --apply RESTORE_FINGERPRINT
python -m whab offline verify --environment sandbox --home /srv/whab-lab/fresh --key-file /srv/whab-lab/transfer.key
```

Require `verified` before first boot. Verification authenticates the entire published inventory on this path, then validates it again without serving, contacting providers, activating plugins, replaying writes or processing jobs. Journal tokens, revision and payload survive the move. Only the destination's private lock identity is rebound, using volume and inode where supported and device and inode elsewhere. Registry paths and applicable home settings follow the new home. Update external service arguments accordingly. Normal host replacement checks remain in force.

## Legacy checkout with a runtime inside it

When a stopped Mac home also contains the WHAB checkout, use `--runtime-only` **on both export commands**. Run the matching installed WHAB from outside the checkout. Keep source files in place. This mode accepts a user-owned checkout directory searchable by others if only the owner can write it. Keep the runtime and its secrets private. The target must still be a fresh, private data directory.

After the fictional key setup above, the mixed-home rehearsal uses this pair in place of the ordinary export commands. Use an unused archive name. Substitute the first command's fingerprint in the second command.

```sh
python -m whab offline export --runtime-only --environment sandbox --home /private/tmp/whab-lab/source --archive /private/tmp/whab-lab/save --key-file /private/tmp/whab-lab/transfer.key
python -m whab offline export --runtime-only --environment sandbox --home /private/tmp/whab-lab/source --archive /private/tmp/whab-lab/save --key-file /private/tmp/whab-lab/transfer.key --apply EXPORT_FINGERPRINT
```

Check `selection` is `runtime-only`. Compare `file_count`, `portable_files` (all `.whab` files, including recovery copies), `saved`, `ledgers` and `journals` at preview, export, restore and verification. The fingerprint covers the selection mode, exact relative paths, directories and file contents, including the approved external copies. Names and contents stay private. A rebuild of excluded code does not alter the approval. Changing selected state requires a new preview. Use the normal restore and verify commands above. Neither accepts a selection flag. Verification checks the **entire** restored data directory, including unexpected additions.

- The exporter includes both environments under `data`, `budgets`, `jobs`, `tls`, `plugin-workers`, `plugin-recovery-archive`, `visual-ui`, `remote-client`, `storage-authority`, `storage-instances` and `relocated-budgets`. It includes dormant budgets, disabled plugin payloads, recovery archives and private journal locks. A machine-specific worker environment still blocks transfer.
- It keeps `.env`, `plugins.json`, the recovery lock, WHAB and plugin recovery files, `settings.json`, `custom-settings.json`, JSON, TOML and INI files under `settings/`, and the exact internal TLS files named in the configuration. Launcher-relative budget paths resolve against the source home. Portable `.whab` files outside the excluded trees travel too. Unregistered older copies remain inert and byte-identical. They do not become active budgets.
- Virtual environments, including `.venv` and `app/.venv`, source trees including `app`, `docs` and `launchers`, Git metadata, build output, dependency trees and disposable caches stay on the source. The exporter checks filenames in source folders for signs of a second home or a misplaced archive. It skips the contents of virtual environments, Git metadata and dependency caches. Reserve those locations for code and caches only. Do not store budgets there. Process records such as stale endpoint, schedule and PID files stay behind. Live host, start and runtime locks still block export. Preview may initialize the two normal host locks.
- On an unclassified entry or signs of a second home, stop and inventory the layout privately with the operator. Keep the original intact. Request a supported mapping with fictional filenames and a description of the file's purpose. Never upload a listing or use whole-home mode to bypass a refusal. No catch-all include, ignore or automatic cleanup is provided.

## Interruptions, refusal and rollback

- Never start a staging directory. A crash can leave private scratch. Keep it isolated and handle it as confidential material. Publication is exclusive and atomic. Retry restore with the same archive, key, path and approval after interruption. An identical untouched restore verifies in place. A different or changed home is refused. Already exported archives are never overwritten.
- Stop on any refusal. Check ownership, clean shutdown, matching builds, locks, key, exact paths, scope and a fresh preview. Unresolved SQLite sidecars, foreign bindings, linked files, executable trees, separate worker environments, unsupported external storage, unvalidated or password-locked containers and ambiguous ownership require resolution on the original installation. Never edit journals, reset credentials, drop pending operations or replace a populated ledger. Do not start the target to try to repair it.
- Keep the original stopped and unchanged. Before any destination activity, rollback can use the original alone. Once the destination has run, its receipt may no longer verify. Stop it and **export its latest state again** with a fresh key and archive, restore to a new unused path on the original platform and verify before switching back. Never alternate two active copies or replay provider operations manually.
- Start exactly one service only after acceptance. Allow its normal pending-operation recovery and scheduler to proceed once. Never add a parallel job runner. Do not use a real connection during rehearsal. For the automated fixture exercise run `python -m pytest tests/test_offline.py` from an isolated Sandbox.
