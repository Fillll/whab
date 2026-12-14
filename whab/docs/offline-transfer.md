# Move a stopped WHAB installation

Use the same WHAB host build, storage plugins and plugin versions on both sides.
This is a whole-home transfer between local macOS and Linux filesystems, including a replacement disk. It is separate from importing an individual budget. Run commands as the single service account. The examples use only a fictional Sandbox. Run from the app environment, outside the home. See `python -m whab offline --help`.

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

## Interruptions, refusal and rollback

- Never start a staging directory. A crash can leave private scratch. Keep it isolated and handle it as confidential material. Publication is exclusive and atomic. Retry restore with the same archive, key, path and approval after interruption. An identical untouched restore verifies in place. A different or changed home is refused. Already exported archives are never overwritten.
- Stop on any refusal. Check ownership, clean shutdown, matching builds, locks, key, exact paths, scope and a fresh preview. Unresolved SQLite sidecars, foreign bindings, linked files, executable trees, separate worker environments, unsupported external storage, unvalidated or password-locked containers and ambiguous ownership require resolution on the original installation. Never edit journals, reset credentials, drop pending operations or replace a populated ledger. Do not start the target to try to repair it.
- Keep the original stopped and unchanged. Before any destination activity, rollback can use the original alone. Once the destination has run, its receipt may no longer verify. Stop it and **export its latest state again** with a fresh key and archive, restore to a new unused path on the original platform and verify before switching back. Never alternate two active copies or replay provider operations manually.
- Start exactly one service only after acceptance. Allow its normal pending-operation recovery and scheduler to proceed once. Never add a parallel job runner. Do not use a real connection during rehearsal. For the automated fixture exercise run `python -m pytest tests/test_offline.py` from an isolated Sandbox.
