# Open - Banking Integration

ERPNext / Frappe app for Open Financial Technologies' Open.money Connected Banking.

- Sync bank accounts and balances
- Import bank statements into **Bank Transaction** (no duplicates)
- Pay Purchase Invoices, Expense Claims (needs HRMS) and Journal Entries from ERPNext
- Payout status tracked from Open's responses, with Payment Entry on success
- Payout reconciliation report (matches payouts to imported bank statement lines)

Requires Frappe / ERPNext v16. Single company.

## Install

This app is distributed privately to Open Connected Banking customers. Follow
[docs/INSTALLATION.md](docs/INSTALLATION.md):

- **Frappe Cloud**: section A. The app goes on a private bench group as a custom app.
- **Self-hosted**: section B. Install with `bench get-app` and the read-only access Bankopen gives you, or from
  an offline release package.
- **Configuration and go-live**: section C.
- **Updates**: section E.

Use the `version-16` branch. Make sure `developer_mode` is off in production
(`bench --site <site> set-config developer_mode 0`).

Changes in each release, and any upgrade steps, are in [CHANGELOG.md](CHANGELOG.md).

## Go-live checklist

1. Give Open the server's **public IP** for whitelisting when your production keys are generated.
2. Open the **Open Settings** page and enter the Sub-Merchant ID, Access Key and Secret Key (production keys).
3. Click **Test Connection**. It should say *Connected*.
4. Open **Bank Accounts** and click **Sync Accounts**. Link each one to the matching ERPNext **Bank Account** (the one with the GL account).
5. Click **Refresh Balances** to confirm the balance.
6. Import statements from the Bank Account form (or use **Statement Requests**). Large date ranges are split automatically.
7. Give users the roles **Open Payout Maker** (creates and initiates) and **Open Payout Approver** (submits OTP / approves). The person who initiates a payout cannot approve it.

No webhook is needed: the app polls Open on a schedule (the ERPNext scheduler must be running).

## Payout status guide

| Status | Meaning |
|---|---|
| Draft | Not yet sent to Open |
| Awaiting OTP | Created in Open, waiting for the approver's OTP |
| Submitted | OTP accepted, bank is processing |
| Completed | All lines paid. Payment Entries are created automatically when the bank returns a reference |
| Partially Completed / Failed | Some / all lines failed. Failed sources stay payable |
| Needs Review | The outcome of a call is not certain (for example a timeout). **Do not re-initiate**: use *Check Status*, the app looks the batch up in Open |

A payout is never retried automatically after a failed or timed-out initiate or submit; the batch id is the idempotency key.

## Notes

- A paid line without a bank reference does not get an automatic Payment Entry. Review it, then create the entry from the payout.
- Request and response body logging is off by default. When it is on, keys, OTPs, tokens and
  account numbers are masked, but other fields (beneficiary names, IFSC, remarks, amounts) are
  stored as sent. Set *Log retention days* in Open Settings to purge old logs daily.
- Beneficiary management (Axis RIB only) is not included.

## Development

Run `bench --site <site> set-config open_sandbox_enabled 1` on a local dev site to enable development-only helpers. Never set it on a production site: the helpers stay hidden and blocked there.
