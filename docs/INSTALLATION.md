# Open Banking Integration for ERPNext: Installation and Setup Guide

Open Banking Integration connects your ERPNext to Open Connected Banking. It lets you:

- sync your bank accounts and balances;
- import bank statements into ERPNext **Bank Transactions**, without duplicates;
- pay Purchase Invoices, Expense Claims and Journal Entries from ERPNext, with maker-checker approval and bank OTP;
- create Payment Entries automatically when the bank confirms a payment;
- reconcile payouts against your bank statement.

**Legend:** steps marked **Required** must be done. Steps marked **Optional** depend on your setup.

---

## 0. Before you start

### 0.1 What you need

| Requirement | Required? | Notes |
|---|---|---|
| ERPNext **v16** on Frappe **v16** | Required | Earlier versions are not supported |
| An active Open Connected Banking subscription | Required | Contact your Open relationship manager |
| Your **Sub-Merchant ID**, **Access Key** and **Secret Key** (production) | Required | Issued by Open. Keep them secret: they authorise payments |
| Access to the app's code | Required | Open gives you this at onboarding (section A or B) |
| A **fixed outbound IP address** for your ERPNext server, registered with Open | Required | Open only accepts API calls from whitelisted IPs (section C.2) |
| A **System Manager** login on your ERPNext site | Required | Needed to install and configure the app |
| HRMS app | Optional | Only needed to pay **Expense Claims** |

### 0.2 ERPNext records to prepare (Required)

1. **Company** with currency INR. The integration works with **one company per site**.
2. For each bank account connected to Open, an ERPNext **Bank Account**. Tick **Is Company Account** and set its **Account** (the GL account). Payment Entries are posted through this account.
3. For each supplier or employee you will pay, a **Bank Account** with the beneficiary's **Bank Account No** and **IFSC**, entered in the **Branch Code** field. Mark it as default for that party.

### 0.3 Choose your installation path

- **Frappe Cloud** (hosted by Frappe): follow section **A**.
- **Your own server** (self-hosted): follow section **B**.

Then everyone follows section **C** (activate and configure).

---

## A. Install on Frappe Cloud

### A.1 Prerequisites (Required)

- A Frappe Cloud account with a **payment method added**. Private bench groups are not available on trial accounts.
- A **private bench group** on **Version 16** that includes **ERPNext**. To create one: Dashboard → **Bench Groups** → **New**, choose version 16, and add ERPNext (and HRMS if needed).
- Your ERPNext site must be **in that private bench group**. A site on a shared/public bench cannot have custom apps. If yours is on one, ask Frappe Cloud support to move it, or create a new site in your bench group.

### A.2 Get access (Required)

Give your Open onboarding contact the **GitHub username** that will connect Frappe Cloud to the app. Open grants it read access to the app repository and confirms by email. If you don't use GitHub, Open will install the app for you (A.4).

### A.3 Add and install the app (Required)

1. Open your **bench group** and go to the **Apps** tab.
2. Click **Add App**, then **Add from GitHub**.
3. Click **Connect To GitHub** and sign in with the GitHub user from A.2. Approve the Frappe Cloud authorisation if asked.
4. Choose:
   - Organization: **bankopen**
   - Repository: **open_banking_integration**
   - Branch: **version-16**
5. Click **Validate App**, then **Add App**.
6. Back on the bench group, click **Update Available** (or **Deploy**), select your site, and click **Deploy and update**. Wait for the deploy to finish.
7. Open your **site**, go to the **Apps** tab, click **Install App**, and choose **Open Banking Integration**.
8. Log in to your ERPNext site. **Open Banking** appears on the desk.

### A.4 Assisted installation (Optional, if A.3 isn't possible)

1. In Frappe Cloud, open **Settings → Team** and invite the deployment account Open gives you. Grant it access to the bench group.
2. Open's engineer adds and deploys the app (steps 1 to 7 above) and confirms.
3. Remove the deployment account from your team.

### A.5 Find your outbound IP (Required, for C.2)

- If your bench group has **SSH access** enabled, open an SSH session and run:
  ```bash
  curl -s https://api.ipify.org
  ```
- Otherwise ask Frappe Cloud support for **the outbound IP of the server hosting your bench group**.

> If Frappe Cloud moves your bench group to another server, this IP changes. Tell Open straight away, or bank calls will fail until the new IP is whitelisted. A Frappe Cloud **dedicated server** (Optional) keeps the IP stable.

---

## B. Install on your own server (self-hosted)

Run all commands as the **bench user** (not root), in your bench directory (for example `~/frappe-bench`). Replace `<site>` with your site name, for example `erp.example.com`.

### B.0 Prerequisites (Required)

- A production bench on **Frappe v16 + ERPNext v16**, set up with `bench setup production` (supervisor and nginx).
- Outbound HTTPS from the server to `banking-api.open.money`.
- A **static outbound IP**. Find it with:
  ```bash
  curl -s https://api.ipify.org
  ```
- `developer_mode` must be **off** on the production site:
  ```bash
  bench --site <site> set-config developer_mode 0
  ```

### B.1 Get access with a deploy key (Required, recommended method)

1. Create a dedicated SSH key on the server, without a passphrase so updates can run unattended:
   ```bash
   ssh-keygen -t ed25519 -N "" -C "open-banking-erp-deploy" -f ~/.ssh/open_banking_deploy
   ```
2. Send **only the public key** to your Open onboarding contact. Never send the file without `.pub`.
   ```bash
   cat ~/.ssh/open_banking_deploy.pub
   ```
3. Add this to `~/.ssh/config`:
   ```text
   Host github-open-banking
       HostName github.com
       User git
       IdentityFile ~/.ssh/open_banking_deploy
       IdentitiesOnly yes
   ```
4. After Open confirms the key is added, test it:
   ```bash
   ssh -T git@github-open-banking
   ```
   The reply should start with "Hi bankopen/open_banking_integration!". It ends with GitHub saying shell access isn't provided; that is expected.

### B.2 Install the app (Required)

```bash
cd ~/frappe-bench
bench get-app --branch version-16 git@github-open-banking:bankopen/open_banking_integration.git
bench --site <site> install-app open_banking_integration
bench --site <site> enable-scheduler
bench restart
```

Check it installed:

```bash
bench --site <site> list-apps
```

The output should include `open_banking_integration`.

### B.3 Install from an offline package (Optional, instead of B.1 and B.2)

Use this if your server cannot reach GitHub. Open sends you `open_banking_integration-vX.Y.Z.bundle` and `SHA256SUMS`.

```bash
# 1. Verify the download
sha256sum -c SHA256SUMS --ignore-missing

# 2. Unpack it into a folder that MUST be named open_banking_integration
mkdir -p ~/open-banking-src
git clone --branch version-16 /path/to/open_banking_integration-vX.Y.Z.bundle ~/open-banking-src/open_banking_integration

# 3. Install
cd ~/frappe-bench
bench get-app ~/open-banking-src/open_banking_integration
bench --site <site> install-app open_banking_integration
bench --site <site> enable-scheduler
bench restart
```

### B.4 Docker installations (Optional)

If you run ERPNext with `frappe_docker`, add the app to your **custom image** following the `frappe_docker` custom-apps documentation. Pass the deploy key from B.1 as a **build secret**; never copy it into the image. Then run `install-app` on your site as in B.2.

---

## C. Activate and configure (everyone)

### C.1 Make sure the scheduler is running (Required)

The app checks statement and payout status in the background every 5 to 10 minutes.

- **Frappe Cloud:** the scheduler is on by default. Check under site **Overview**.
- **Self-hosted:**
  ```bash
  bench --site <site> scheduler status
  ```
  It should say *enabled*. If not, run `bench --site <site> enable-scheduler`.

### C.2 Register your IP with Open (Required)

Send your onboarding contact the outbound IP from **A.5** or **B.0**. Wait for confirmation that it is whitelisted for your **production** keys. Until then, *Test Connection* will fail.

### C.3 Enter your credentials (Required)

1. In ERPNext, open **Open Banking → Setup → Open Settings**. You can also search "Open Settings" in the awesome bar.
2. Fill in:

   | Field | Value |
   |---|---|
   | Base URL | Leave as `https://banking-api.open.money` unless Open tells you otherwise |
   | Sub-Merchant ID | From Open |
   | Access Key | From Open (production) |
   | Secret Key | From Open (production) |
   | Default Transaction Type | Optional. IMPS (default), NEFT or RTGS |
   | Enable Scheduled Sync | Optional. Tick to refresh balances hourly and accounts daily |
   | API Log Retention (days) | Optional. Default 30; 0 keeps logs forever |
   | Log Request Bodies / Log Response Bodies | Optional. Leave **off** except while troubleshooting |

3. Click **Save**.
4. Click **Test Connection**. You should see **Connected**. If not, see section F.

> The keys are stored encrypted with your site's encryption key. If you restore a backup onto a **different** site without its `encryption_key`, enter the keys again.

### C.4 Give users their roles (Required)

Open **User** records in ERPNext and assign roles:

| Task | Role needed |
|---|---|
| Configure Open Settings, view the API audit log | System Manager |
| Sync accounts, refresh balances, fetch statements | Accounts Manager |
| View accounts and statements, match statement lines | Accounts User |
| Create and **initiate** payouts | **Open Payout Maker** |
| **Approve** payouts with the bank OTP; create Payment Entries | **Open Payout Approver** |

> The person who initiates a payout cannot approve it. Give Maker and Approver to **different people**.

### C.5 Connect your bank accounts (Required)

1. Go to **Open Banking → Bank Accounts** and click **Sync Accounts**. The accounts linked to your Open subscription appear.
2. Open each account, set **ERPNext Bank Account** to the matching company Bank Account from 0.2, and **Save**.
3. Click **Refresh Balances** on the list, or **Refresh Balance** on an account, and check the balance matches your bank.

### C.6 Import statements (Required for reconciliation)

1. Open a bank account and click **Fetch Statement**. Choose the dates; up to 366 days, and longer ranges are split automatically.
2. Lines become **Bank Transactions** in ERPNext. Lines already imported are skipped, so overlapping dates are safe.
3. Some banks (for example HDFC) prepare statements in the background. The request shows **Pending** and completes automatically. Use **Statement Requests → Retry Pending** to check now.
4. On a completed **Statement Request**, use **Match by UTR** to reconcile with existing Payment Entries.

### C.7 Your first payout (Optional, if you use payouts)

1. **Maker:** go to **Open Banking → Payouts → New**.
   - Choose the debit **Open Bank Account** and the transaction type.
   - Add lines: pick the Purchase Invoice, Expense Claim or Journal Entry. Beneficiary details fill in from the party's Bank Account. **Pay Bills** pays several invoices of one supplier in one line.
   - Save, then click **Initiate with Open**.
2. The bank sends an OTP to your registered approver. For ICICI, it also sends a transaction token.
3. **Approver** (a different user): open the payout, click **Enter OTP & Submit**, and enter the OTP (and the token for ICICI).
4. The status updates automatically. When the bank confirms a line, a **Payment Entry** is created with the bank reference (UTR).
5. If a payout shows **Needs Review**, **do not create it again**. Click **Check Status**: the app asks Open what happened.
6. **Payout Reconciliation** (under Open Banking) matches payouts against imported statements.

### C.8 Test site with sandbox keys (Optional, never on production)

To try the app on a **separate test site** with Open sandbox keys, enable sandbox mode on that site only:

- **Self-hosted:** run `bench --site <test-site> set-config open_sandbox_enabled 1`.
- **Frappe Cloud:** add `open_sandbox_enabled` = `1` under the test site's **Site Config**.

Production sites reject sandbox keys (`sb_...`) on purpose.

---

## D. Daily operation

- Balances and accounts refresh automatically if **Enable Scheduled Sync** is ticked. Otherwise use the buttons in C.5.
- Payout status is checked every 5 minutes. Statement requests waiting on the bank are checked every 10 minutes.
- Every call to Open is recorded in **Open Banking → Setup → API Audit Log**, visible to System Managers only. Secrets, OTPs and account numbers are masked.

---

## E. Updating to a new version

Open announces each release with release notes. Read the **Upgrade notes** first.

### E.1 Frappe Cloud

1. **Required:** take a site backup (Site → **Backups** → **Schedule a Backup**).
2. **Required:** in your bench group, click **Update Available** (or **Deploy**), select your site, and click **Deploy and update**.
3. **Required:** after the update, open **Open Settings** and click **Test Connection**.

### E.2 Self-hosted

```bash
cd ~/frappe-bench

# 1. Back up (Required)
bench --site <site> backup --with-files

# 2. Pause users during the update (Recommended)
bench --site <site> set-maintenance-mode on

# 3. Get the new version (Required)
git -C apps/open_banking_integration pull --ff-only upstream version-16
#    Offline package users instead run:
#    git -C apps/open_banking_integration pull --ff-only /path/to/open_banking_integration-vX.Y.Z.bundle version-16

# 4. Apply database changes and rebuild assets (Required)
bench --site <site> migrate
bench build --app open_banking_integration

# 5. Restart and reopen (Required)
bench --site <site> set-maintenance-mode off
bench restart
```

Check the installed version with `bench version`, then run **Test Connection** in Open Settings.

> `bench update` also works, but it updates **every** app on your bench (Frappe and ERPNext included). Use the steps above to update only this app.

### E.3 Rolling back (Optional, only if a release causes a problem)

Restore the backup from E.1 or E.2. Database changes made by `migrate` are not reversed by switching code, so restoring the backup is the safe way back. Then tell Open support. Self-hosted users can pin the previous version until a fix is released:

```bash
git -C apps/open_banking_integration checkout vX.Y.Z   # the previous version
bench build --app open_banking_integration && bench restart
```

Return to the release branch later with `git -C apps/open_banking_integration checkout version-16`, then follow E.2.

---

## F. Troubleshooting

| What you see | Likely cause | What to do |
|---|---|---|
| "Open Banking Integration is not configured" | Open Settings incomplete | Fill in all fields in C.3 and save |
| Test Connection fails with an authorisation error, or "Open could not identify your account" | Wrong Sub-Merchant ID or keys, or sandbox keys on production | Re-enter the production keys exactly as issued |
| Test Connection fails or times out right after setup | Server IP not whitelisted, or outbound HTTPS blocked | Confirm your IP with Open (C.2). Check firewall access to `banking-api.open.money` |
| Worked before, now every call fails (Frappe Cloud) | The bench group moved server, so the IP changed | Find the new IP (A.5) and send it to Open |
| "Sandbox keys (sb_...) are not allowed on this site" | Sandbox keys on a production site | Use production keys |
| Statement Request stuck on **Pending** | Scheduler off, or the bank is still preparing it | Check C.1. Use **Retry Pending**. Requests time out after 24 hours |
| "This bank account is not linked to an ERPNext Bank Account yet" | Step C.5.2 skipped | Set **ERPNext Bank Account** on the Open Bank Account |
| Payout in **Needs Review** | The bank's response was uncertain, for example a timeout | Click **Check Status**. Never re-create the payout |
| Paid line without a Payment Entry | The bank returned no reference | An Approver reviews it, then uses **Actions → Create Payment Entries (no bank reference)** |
| "Expense Claim is not available on this site" | HRMS not installed | Install HRMS, or pay through Purchase Invoices or Journal Entries |
| App missing from **Add App** on Frappe Cloud | No repository access, or the site is on a public bench | Confirm with Open that your GitHub user has access (A.2). Use a private bench group (A.1) |

When contacting support, include:
- your site URL;
- the app version (`bench version`, or the Apps tab on Frappe Cloud);
- the time of the problem;
- for a failed call, the matching **API Audit Log** entry.

**Never send your keys or OTPs.**

---

## G. Uninstalling (Optional)

> Uninstalling deletes the app's own records: Open Settings, Open Bank Accounts, Payouts, Statement Requests and API logs. Bank Transactions and Payment Entries already created in ERPNext stay. Take a backup first.

- **Frappe Cloud:**
  1. On the site's **Apps** tab, uninstall **Open Banking Integration**.
  2. Optionally, remove the app from the bench group's **Apps** tab and deploy.
- **Self-hosted:**
  ```bash
  bench --site <site> backup --with-files
  bench --site <site> uninstall-app open_banking_integration
  bench remove-app open_banking_integration
  bench restart
  ```

Ask Open to revoke your API keys and app access when you stop using the service.

---

## Support

Contact your Open onboarding or support team through the channel in your service agreement.
