# Prepare a Taldoko installer request offline

Use this planner after an independent review of the complete unsigned build.
It lists the three installer inputs for a possible external handoff. It grants
no approval, sends nothing and leaves [signed mode disabled](../../docs/15-release-signing.md).

## Run from a trusted checkout

1. Get both pins from the independent review record. Set `REVIEW_COMMIT` to the
   full 40-character source commit and `REVIEW_PIN` to the 64-character SHA-256
   of the exact `SHA256SUMS` bytes, including line endings. Use lowercase hex.
   Never derive these values from the candidate you are checking.
2. Keep the complete candidate on a local, immutable snapshot with trusted
   parent directories. Keep the tools and working directory outside it. Use
   Python 3.11 or newer and reviewed copies of the planner, the
   [manifest verifier](../release_manifest.py) and [return verifier](verify_return.py).
3. Run from the repository root. Replace `./reviewed` with the snapshot directory.

```sh
python3 -I -S -B scripts/signing-handoff/prepare_request.py ./reviewed \
  --reviewed-sums-sha256 "$REVIEW_PIN" --commit "$REVIEW_COMMIT"
```

Keep the request only on exit 0 with one complete JSON object. Help and errors
go to stderr. If capturing stdout, use a fresh destination outside the candidate.

## Read the request

The planner accepts `branch` with `branch-candidate` or `tag` with
`unsigned-evaluation`. It checks the pinned metadata, the full manifest, all
12 release assets and any CI archive checksum files. It rejects linked files,
unknown metadata fields and duplicate installer digests. Before printing, it
rehashes every asset against the original pinned list and rechecks the records.

The single UTF-8 line has sorted keys and ends with LF. Its `format` is
`taldoko-installer-request-v1`. It carries `version`, `commit`, `referenceType`,
`releaseMode`, `reviewedSumsSha256` and `artifacts`. Each artifact key is an
exact basename with a destination `host` and a lowercase `inputSha256`.
For 0.1.8 and later, use these names. Replace V with the full version, including
any prerelease suffix such as `0.1.8-rc.1`.

| Basename | Host |
| --- | --- |
| `Taldoko_V_aarch64.dmg` | macOS |
| `Taldoko_V_x64_en-US.msi` | Windows |
| `Taldoko_V_x64-setup.exe` | Windows |

The full candidate also includes `Taldoko.spdx.json`, `taldoko.html` and the
Taldoko Linux installers. CLI archive names still begin with `clearsign-`.
Only the three installers above enter the request.

The pins bind the request to bytes. Provenance, archive contents and absence of
publisher signatures require separate review. An external recipient must check
the independent authorization and rehash the exact bytes at use. This proposed
format includes no signing service. For returned files, follow the separate
[receipt and publisher checks](README.md) on each native host.

Run the offline tests with inert fixtures from the repository root.

```sh
python3 -I -S -B -m unittest discover -s scripts/signing-handoff -p test_prepare_request.py -v
```

## Historical builds

For 0.1.7 and earlier, keep the original `ClearSign_V_` installer prefix,
`ClearSign.spdx.json` and `clearsign.html`. The numeric version selects one set
of names. Mixing sets or renaming an approved file blocks the request.
