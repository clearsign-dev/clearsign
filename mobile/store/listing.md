# Taldoko listing drafts · English

Internal draft for a finished build. Keep the developer preview in testing. Confirm rights to the name and artwork before submission. Copy only verified text, without headings or instructions.

| Store field | Draft |
| --- | --- |
| [App Store](https://developer.apple.com/help/app-store-connect/reference/app-information/app-information/) name and [Google Play](https://support.google.com/googleplay/android-developer/answer/9859152?hl=en) title | Taldoko |
| Apple subtitle | Review Safe transactions |
| [Apple keywords](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information/) | json,hash,calldata,nonce,delegatecall,decoder |
| Play short description | Review Safe transaction details and check the signing hash offline. |

## Full description for both stores

See what a Safe transaction asks you to sign. Open Review, tap Example, then tap Review transaction. The public Bybit example shows why a matching hash can still come with a critical warning.

You can also paste or import a supported public Safe record as JSON, up to 1 MiB. Taldoko checks it offline without an account. It calculates the signing hash from the transaction fields on your device. Compare the full hash with a separate trusted display. Read all findings, including warnings about operations such as DELEGATECALL. Taldoko flags gaps in what it can interpret and can refuse a review.

Taldoko sends no review input to a server. Paste reads your clipboard when you tap it. Your system may sync clipboard contents. A document provider may fetch a file from cloud storage, and importing creates a local cache copy.

Taldoko cannot connect to a wallet, read balances, sign transactions or send funds. Never enter a recovery phrase or private key. A matching hash cannot prove who supplied the record, how a contract will behave or whether a transaction is safe.

## Optional paragraph for the dedicated comparison screen

Include the following only after both store builds pass the comparison walkthrough. Insert it before the paragraph about data handling.

In Payments, try the ENS example to spot a changed recipient. To check a proposal, supply an independent payment list and the Safe record as separate JSON texts. Taldoko compares recipients, token addresses and raw amounts in order for supported Safe v1.3+ proposals with 1–32 ERC-20 transfers and zero gas and refund fields. Read the warnings even when every row matches.
