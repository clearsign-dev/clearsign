# Roadmap

The immediate question is whether a second reviewer can find a changed
payment before a Safe proposal reaches the signers. Test that with public
examples first. The [current downloads](https://github.com/clearsign-dev/clearsign/releases)
and the source tree can expose different features. Record which one you use.

## 1. Observe a review

Give the reviewer an ordered payment list and a proposal obtained separately.
Use a synthetic change to a public example and a matching control. Ask which
row changed, what stayed the same and which warnings still need investigation.
Record refusals, wrong answers, time, requests for help and whether anyone
chooses to repeat the check on another day. Keep real payroll, keys, addresses
of participants and private proposals out of the exercise.

A single changed payment reported as a match should pause the exercise.
Reproduce the discrepancy, fix it and repeat the check with fresh examples.
Do not treat a successful comparison as permission to sign.

- [Review a Safe payout](17-payment-review.md)
- [What the benchmark measures](18-payment-benchmark.md)

## 2. Add support where reviewers get stuck

Collect the reasons for refusals without asking for private input. Prioritise
formats that repeatedly block a useful check. Require an unambiguous format,
independent reference cases, malformed-input tests, explicit resource limits
and consistent results across supported interfaces. Report the denominator,
including unsupported cases, before and after a change.

Test the [embedding interface](16-embedding.md) with a wallet or treasury tool.
It must preserve warnings and invalidate old results when inputs change.
A host that supplies both the proposal and the expected list cannot establish
independent intent.

## 3. Distribute a verifiable build

Use the [independent review request](19-independent-review.md) to identify the
code covered, list later changes separately and retest any corrections.
Rebuild the pinned artifacts from the candidate commit. Exercise desktop
installation on clean machines and the phone journeys on physical devices.
Keep publisher credentials out of source builds. A stable desktop release
also needs a separately controlled signer, native signature checks and a
tested recovery process. Track these in the [release guide](15-release-signing.md).

## 4. Test a dedicated device separately

The [platform experiments](../platform/README.md) exercise isolation and
boot checks in emulation. A device proposal needs hardware with verifiable
boot, a trusted display and input path, key protection, reliable updates
and recovery tests. Establish those properties on the chosen hardware
before relying on it for custody. They cannot be inferred from desktop tests.

The [earlier plan](https://github.com/clearsign-dev/clearsign/blob/fc81c3df355c37d4b5a8f18d59cd954bd347fe9a/docs/07-timeline.md)
records the original dates and assumptions.
