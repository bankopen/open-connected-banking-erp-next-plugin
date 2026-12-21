# Changelog

All notable changes to Open Banking Integration are listed here.
The project uses [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`.

Every release entry has these sections, leaving out any that are empty:
**Added**, **Changed**, **Fixed**, **Security**, **Upgrade notes**.
*Upgrade notes* list anything a customer must do beyond the standard update steps
in [docs/INSTALLATION.md](docs/INSTALLATION.md), section E.

## [1.0.0] - Unreleased

First customer release. Supports Frappe v16 with ERPNext v16, single company.

### Added

- **Open Settings**: Sub-Merchant ID, Access Key and Secret Key, Test Connection, and an API audit log with
  optional, masked request and response bodies and a retention period.
- **Bank accounts**: sync Open accounts, link them to ERPNext Bank Accounts, refresh balances.
- **Statements**: import into Bank Transaction without duplicates. Large date ranges are split automatically,
  and Statement Requests can be retried.
- **Payouts**: pay Purchase Invoices, Expense Claims (needs HRMS) and Journal Entries.
  - Maker-checker roles: Open Payout Maker and Open Payout Approver.
  - OTP submission.
  - Status tracking from Open's responses, with a *Needs Review* state when an outcome is uncertain.
  - Payment Entry created automatically when the bank returns a reference.
- **Payout reconciliation report**: matches payouts to imported bank statement lines.
- **Scheduled jobs** (the ERPNext scheduler must be running):
  - poll payout status every 5 minutes;
  - poll pending statements every 10 minutes;
  - refresh balances hourly;
  - sync accounts and purge old API logs daily.

### Upgrade notes

- None. This is a first install: follow [docs/INSTALLATION.md](docs/INSTALLATION.md).
