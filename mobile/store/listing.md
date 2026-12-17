# ClearSign listing drafts · English

Internal draft for a finished build. The current developer preview belongs in testing. Confirm the final name and rights before using these fields. Copy only verified text, without headings or instructions.

| Store field | Draft |
| --- | --- |
| [App Store](https://developer.apple.com/help/app-store-connect/reference/app-information/app-information/) name and [Google Play](https://support.google.com/googleplay/android-developer/answer/9859152?hl=en) title | ClearSign |
| Apple subtitle | Offline transaction review |
| [Apple keywords](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information/) | json,hash,calldata,nonce,delegatecall,decoder |
| Play short description | Review supported Safe transaction JSON and check its signing hash offline. |

## Full description for both stores

Review a supported Safe transaction record offline without an account. Paste the original JSON, open a saved file or try the built-in example. The record limit is 1 MiB.

ClearSign recomputes the signing hash on your device. Compare it with a trusted source. Read the transaction fields and findings, including warnings about operations such as DELEGATECALL. The app flags gaps in what it can interpret and can refuse a review.

ClearSign sends no review input to a server. Paste reads your clipboard when you tap it. Your system may sync clipboard contents. A document provider may fetch a file from cloud storage, and importing creates a local cache copy.

ClearSign cannot connect to a wallet, read balances, sign transactions or send funds. Never enter a recovery phrase or private key. A matching hash cannot prove who supplied the record, how a contract will behave or whether a transaction is safe.

## Optional paragraph for the dedicated comparison screen

Include the following only after both store builds pass the comparison walkthrough. Insert it before the paragraph about data handling.

Compare an independently supplied payment list with a proposed Safe transaction. Enter the two original JSON texts separately. For supported Safe v1.3+ proposals with 1–32 ERC-20 transfers, compare recipients, token addresses and raw amounts in order. Read the findings even when every row matches.
