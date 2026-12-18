# Review a public Safe proposal

Try a public record first. Taldoko reads the signed fields, computes a
Safe transaction hash and flags operations it recognises. The reviewer
requires no keys. Never paste a seed phrase or a private key.

## From a downloaded CLI archive

The archive contains the executable. The sample fixture below lives in the
source repository. From the extracted directory, you can instead supply a
public Ethereum mainnet Safe record in `tx.json` and run

```sh
./clearsign safe-json tx.json --chain-id 1
```

Use [the source guide](https://github.com/clearsign-dev/taldoko/blob/main/docs/06-using-it-before-you-sign.md)
for links to the rest of the project. Check that the guide matches your build.

## Run the example from source

From the repository root, use the bundled public Bybit transaction.

```sh
cd signing-core &&
cargo build --release --locked -p clearsign-cli &&
./target/release/clearsign safe-json \
  crates/clearsign-cli/tests/fixtures/bybit-safe-tx.json --chain-id 1
```

Expect exit code **3** and `SAFE_DELEGATECALL`. The data begins with
`0xa9059cbb`, a selector often used for a token transfer. The operation
runs another contract's code in the Safe's context. That code can change
the Safe's storage. A transfer label would hide the important part.

## Check a second record

Use **Paste or drop** in the [review window](https://github.com/clearsign-dev/taldoko/blob/main/app/README.md) or save the
original Safe transaction service JSON as `tx.json`. The CLI example below
uses Ethereum mainnet. Verify the network independently.

```sh
./target/release/clearsign safe-json tx.json --chain-id 1
```

Local review works offline. **Fetch by hash** sends the network and Safe
transaction hash to Safe's service. For a public mainnet record you can also
replace `<safeTxHash>` below with the full Safe transaction hash. An execution
transaction hash identifies a different object.

```sh
curl --proto '=https' -fsS \
  'https://api.safe.global/tx-service/eth/api/v1/multisig-transactions/<safeTxHash>/' \
  -o tx.json
```

The reviewer ignores the service's decoded description. The service can
still supply a self-consistent record for a proposal you never intended.

## What to compare

1. Establish the intended Safe, network, version, nonce and payment instructions
   independently of the proposal. Check full addresses, raw integer amounts,
   token contracts, operation types and every call in a batch.
2. Compare the **complete** computed Safe hash with the one on a trusted
   signing device. If that device shows a different digest type, truncates it
   or gives no way to compare, you cannot establish a match here.
3. Stop on a mismatch, refusal, unexpected operation or unresolved warning.
   A matching hash can describe a dangerous transaction. An older Safe
   domain can omit the chain ID, so a match alone cannot establish the network.

For `safe-json`, **1** means error or refusal, **3** means at least one
CRITICAL finding, **2** means BLIND without a CRITICAL finding, and **0**
can still include warnings. No exit code authorises a signature.

## Limits

The computer presenting the review must be trusted. Decoding does not
simulate execution, authenticate a contract's implementation or bind a
separate wallet to this result. Unknown calls can remain BLIND even when
a payment list matches. The development signing tools are for public
fixtures and test keys only. Check the [supported formats](https://github.com/clearsign-dev/taldoko/blob/main/docs/10-what-is-supported.md)
and [verification status](https://github.com/clearsign-dev/taldoko/blob/main/docs/03-verification-status.md) before evaluating a build.
