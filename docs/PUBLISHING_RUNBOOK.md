# Open Banking Integration: Publishing and Distribution Runbook (internal)

Audience: Bankopen release managers and the customer onboarding team. Not for customers: this file is
excluded from release packages by `.gitattributes`.
The customer-facing guide is [INSTALLATION.md](INSTALLATION.md).

Legend: **[M]** mandatory, **[R]** strongly recommended, **[O]** optional.
Items marked **(approval)** change code, licence, repositories or visibility and need sign-off before anyone does them.

---

## 0. Status (21 December 2026)

**Confirmed distribution decision:**
- The GitHub development repository stays **private**.
- **No** public Frappe Marketplace listing.
- **Frappe Cloud:** private custom app on the customer's private bench group.
- **Self-hosted ERPNext:** controlled GitHub access (per-customer deploy keys) or release packages.
- Repository visibility and licence do not change without approval.

| Area | State |
|---|---|
| Pre-release changes 2.1 #1 to #4, #7, #9, #10 | Done on branch `release/v1.0.0-prep`. Not yet merged to `main` |
| Security fixes (2.1 #5), licence decision (2.1 #6) | Open: each needs approval |
| Distribution repo, machine user, token, rulesets, Frappe Cloud GitHub App (section 2.3) | Not started. Creating the distribution repo needs approval |
| Frappe Cloud QA team and dry run (2.4, 5.4) | Not started. Mandatory before the first customer |
| First release `v1.0.0` (section 4) | Blocked on all of the above |

---

## 1. Decision summary

### 1.1 Frappe Cloud Marketplace: not used

Frappe Cloud's own publishing rules (checked December 2026) say a Marketplace app must be:

- on GitHub, owned by the publisher, and **public**. The dashboard does not accept a private repository.
- licensed **MIT or GPL-compatible**.
- backed by passing CI, with a logo, a 40 to 80 character summary, and Website, Support, Documentation, Terms of Service and Privacy Policy links. Review takes up to 10 days.

Paid Marketplace plans do not change this, and Frappe Cloud documents no private or customer-only listing. That conflicts with the customer-only model, so the Marketplace is **not used**.

### 1.2 Distribution model

| Channel | How the customer gets the code | Access control |
|---|---|---|
| Frappe Cloud | Custom app on the customer's **private bench group**, added from GitHub | Frappe Cloud GitHub App on the Bankopen org, limited to the distribution repo. Method A (customer GitHub access) or method B (Bankopen-assisted), section 5 |
| Self-hosted | `bench get-app` over SSH | One **read-only deploy key per customer** on the distribution repo, revocable |
| Self-hosted, offline | Release package (`.bundle`) from the GitHub Release, sent over a secure channel | Delivered per customer |

Code reaches customers only through a **separate private distribution repo**, `bankopen/open_banking_integration`, which holds release snapshots. The development repo is never shared with customers.

Why a separate repo:
- Customers never see development history, branches, CI config or internal files.
- Access grants (deploy keys, collaborators, the Frappe Cloud GitHub App) touch one small repo.
- **The repo name must equal the app name.** `bench get-app` names the app after the cloned folder, so `open_banking_integration` avoids a mismatch with the development repo name.

### 1.3 Source-code protection: what is realistic

- Self-hosted customers run the Python and JS on their own servers, so they can always read them. Frappe Cloud private benches offer SSH access, so the same applies there.
- Obfuscation (PyArmor, Cython) is fragile with Frappe's module loading and migrations, and JS cannot be hidden. Not recommended.
- Real protection comes from:
  1. **Licence terms.** The current MIT licence lets any recipient redistribute the code. A proprietary customer licence (EULA) closes that. This is a decision for Bankopen. **(approval)**
  2. **Access control**, section 2.3, revoked at contract end (7.7).
  3. **The server-side gate.** The plugin does nothing without Open-issued keys and an IP whitelisted by Open.

---

## 2. One-time setup (Bankopen)

### 2.1 Pre-release changes

| # | Item | Level | Status |
|---|---|---|---|
| 1 | `pyproject.toml`: `[tool.bench.frappe-dependencies]` with `frappe = ">=16.0.0-dev,<17.0.0"`. Frappe Cloud's custom-app guide requires it, and bench checks it | **[M]** | Done on branch |
| 2 | `__version__ = "1.0.0"` in `open_banking_integration/__init__.py`. Release tags are checked against it | **[M]** | Done on branch |
| 3 | `CHANGELOG.md` with a `1.0.0` entry marked *Unreleased*. The release PR sets the date (4.1) | **[M]** | Done on branch |
| 4 | `README.md` install section points to `docs/INSTALLATION.md`. It used to have a placeholder URL | **[M]** | Done on branch |
| 5 | Security items from the audit: POST-only on state-changing methods, an allowlist for Base URL, the maker-checker gaps | **[R] (approval)** | Open |
| 6 | Licence: switch to a proprietary EULA, or confirm MIT on purpose | **[R] (approval)** | Open. MIT is unchanged |
| 7 | `.gitattributes` with `export-ignore` for `.github/`, `CLAUDE.md`, lint configs and this runbook. Keeps internal files out of the distribution repo and packages | **[R]** | Done on branch |
| 8 | `erpnext = ">=16.0.0-dev,<17.0.0"` in the same pyproject table | **[O]** | Not done. Confirm bench and Frappe Cloud accept it during the dry run first |
| 9 | CI (`ci.yml`) runs `bench init --frappe-branch version-16`. Without the pin, CI tested the default Frappe branch instead of v16 | **[M]** | Done on branch |
| 10 | `.github/workflows/release.yml` (section 4.2). Runs CI through `workflow_call` before publishing | **[M]** | Done on branch. Needs section 2.3 before it can run |

Merge `release/v1.0.0-prep` into `main` through a pull request before tagging anything.

### 2.2 Private GitHub integration: how the pieces connect

```
 Development repo (private)            Distribution repo (private)               Customers
 bankopen/open-connected-banking-      bankopen/open_banking_integration
 erp-next-plugin
                                        version-16  (one commit per release)
  main ── tag vX.Y.Z ──► Release ─────► tags vX.Y.Z                       ──► Frappe Cloud bench group
                         workflow       GitHub Releases:                        (Frappe Cloud GitHub App,
                         (CI, then      .tar.gz, .bundle, SHA256SUMS             selected repo only)
                         publish with                                     ──► Self-hosted bench
                         DIST_PUSH_TOKEN)                                       (read-only deploy key)
                                                                          ──► Offline bundle
                                                                                (secure channel)
```

Credentials and grants:

| Credential or grant | Held by | Scope | Stored in | Review or rotate |
|---|---|---|---|---|
| `DIST_PUSH_TOKEN` (fine-grained PAT) | Release machine user | Distribution repo only: Contents read and write, Metadata read | Development repo, Actions secret | Expires at most 1 year. Calendar reminder 30 days before |
| Frappe Cloud GitHub App installation | Bankopen org | "Only select repositories": `open_banking_integration` | GitHub org settings → GitHub Apps | Quarterly: confirm it lists only that repo |
| Deploy key, one per self-hosted customer | Customer server (private half); distribution repo (public half) | Read-only, one repo | Customer's `~/.ssh` | Quarterly against the access register. Delete at offboarding |
| Outside collaborator (Frappe Cloud method A) | Customer's GitHub user | **Read** on the distribution repo | Repo → Collaborators | Quarterly. Remove at offboarding |
| Release managers team | Named Bankopen staff | May create `v*` tags in the development repo | Org teams | When staff change |

Nobody outside Bankopen ever gets access to the development repo.

### 2.3 Private GitHub integration: setup, in this order

Do every step as a Bankopen **org owner** unless noted. Rulesets on private repos need GitHub Team or Enterprise.

**Step 1. Org security [M]**
- Org *Settings → Authentication security*: require two-factor authentication.
- *Settings → Member privileges*:
  - base permission **No permission**;
  - forking of private repositories **off**;
  - repository creation limited to owners, if acceptable.
- *Settings → Personal access tokens*: allow fine-grained tokens and **require approval**, so the org owner approves the release token in step 4.
- Check that the org's deploy key policy allows deploy keys (org owners can turn them off).

**Step 2. Release machine user and teams [M]**
- Create a dedicated GitHub account for releases, for example a `bankopen-release-bot` account. Its email is a shared team mailbox, never a person's. Turn on 2FA and keep the recovery codes in the team password manager.
- Invite it to the org as a member. It uses one paid seat.
- Create the team `release-automation` with only the machine user in it.
- Create the team `release-managers` with the people allowed to cut releases.

**Step 3. Distribution repo `bankopen/open_banking_integration` [M] (approval)**
- *New repository*, owner `bankopen`, name exactly `open_banking_integration`, **Private**, no template.
- Seed it from a terminal. The first release replaces this file.
  ```bash
  git init -b version-16 open_banking_integration && cd open_banking_integration
  echo "Release snapshots of Open Banking Integration. See the GitHub Releases." > README.md
  git add README.md && git commit -m "Initialise distribution repo"
  git remote add origin git@github.com:bankopen/open_banking_integration.git
  git push -u origin version-16
  ```
- *Settings → General*:
  - default branch `version-16`;
  - turn off Wikis, Issues, Projects and Discussions;
  - turn off "Allow forking".
- *Settings → Collaborators and teams*: `release-automation` **Write**. Nobody else, except outside collaborators added per customer for method A.
- *Settings → Rules → Rulesets → New branch ruleset*:
  - name `protect version-16`, target `version-16`, enforcement Active;
  - rules: Restrict deletions, Block force pushes, Restrict updates;
  - bypass list: `release-automation`.
- *New tag ruleset*:
  - name `protect release tags`, target pattern `v*`;
  - rules: Restrict creations, Restrict updates, Restrict deletions;
  - bypass list: `release-automation`.

**Step 4. Release token `DIST_PUSH_TOKEN` [M]**
- Signed in as the machine user: *Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*.
  - Resource owner: `bankopen`.
  - Expiration: at most 1 year.
  - Repository access: Only select repositories → `open_banking_integration`.
  - Repository permissions: **Contents: Read and write**. Metadata: Read is added automatically.
- Org owner: *Org settings → Personal access tokens → Pending requests* → approve it.
- Development repo: *Settings → Secrets and variables → Actions → New repository secret*, name `DIST_PUSH_TOKEN`. Paste the token there and nowhere else; never in chat, email or a file.
- Alternative **[O]**: a Bankopen-owned GitHub App installed only on the distribution repo, used through `actions/create-github-app-token`. Its tokens are short-lived, but it is more setup. The workflow change is small.

**Step 5. Development repo protections [M]**
Repo `bankopen/open-connected-banking-erp-next-plugin`. Visibility does not change.
- Branch ruleset on `main`:
  - require a pull request with 1 approval;
  - require the status checks `Server` (CI) and `Frappe Linter`;
  - block force pushes and deletion.
- Tag ruleset on `v*`:
  - Restrict creations, updates and deletions;
  - bypass list: `release-managers`.
- **[O]** *Settings → Environments → New environment* `release` with required reviewers. Then uncomment `environment: release` in `release.yml`, so every publish needs a second person.
- **[R]** *Settings → Code security*: turn on secret scanning and push protection, if the GitHub plan includes them. `CLAUDE.md` requires secret checks on every commit, and nothing enforces that today.

**Step 6. Frappe Cloud GitHub App [M]**
- An org owner, signed in to Bankopen's Frappe Cloud QA team (2.4), goes to the bench group, opens **Apps** and clicks **Add App → Add from GitHub → Connect To GitHub**.
- GitHub shows the Frappe Cloud app installation page:
  1. Choose the `bankopen` org.
  2. Select **Only select repositories → `open_banking_integration`**. Never All repositories, and never the development repo.
  3. Read the requested permissions, record them in the access register, then click **Install**.
- To change the selection later: `https://github.com/organizations/bankopen/settings/installations` → Frappe Cloud → **Configure**.
- If a non-owner starts this, GitHub sends an installation request to the org owners instead. An owner must approve it with the same repository selection.

**Step 7. Verify the integration [M]**
1. From an account outside `release-managers`, try to push a tag such as `v0.0.0-test` to the development repo. The ruleset must refuse it.
2. As a test GitHub user with no access, open `https://github.com/bankopen/open_banking_integration`. It must return 404.
3. In Frappe Cloud (QA team), **Add from GitHub** lists `open_banking_integration` under `bankopen` and no other Bankopen repo.
4. The first release, `v1.0.0` (section 4), is the end-to-end test of the token and the rulesets. Check 4.1 step 5 carefully.

### 2.4 Frappe Cloud: Bankopen's own test team

- **[M]** A separate Frappe Cloud team that plays the customer, for example "Bankopen Release QA".
  - Add a payment method. Private bench groups are not available on trial.
  - Create a private bench group on Frappe v16 with ERPNext (and HRMS, to cover Expense Claims), plus one site. Sites start at the USD 25 plan.
- **[M]** Run the **Frappe Cloud dry run** (section 5.4) before the first customer. Then update the customer guide with whichever access method works.

---

## 3. Versioning policy

- Semantic versioning, `vMAJOR.MINOR.PATCH`, matching `__version__`.
  - **PATCH:** fixes only, no schema changes.
  - **MINOR:** new features. May add fields or patches, always backward compatible.
  - **MAJOR:** breaking changes, or a new Frappe major. A Frappe v17 port gets a new `version-17` branch in the distribution repo, and `version-16` keeps receiving fixes for an agreed period.
- `version-16` only ever moves forward, one commit per release. Never force-push it, because Frappe Cloud and self-hosted customers pull from it.
- Every schema or data change ships with an entry in `patches.txt`. Customers' `migrate` applies it.
- Release candidates (for example `v1.1.0-rc.1`) can be tagged for internal testing. The release workflow only publishes tags that match `vX.Y.Z`.

---

## 4. Release process (every release)

### 4.1 Steps

1. **[M]** All work for the release is merged into `main` and CI is green.
2. **[M]** Open a release PR on `main` with:
   - the `__version__` bump;
   - the `CHANGELOG.md` entry `## [X.Y.Z] - YYYY-MM-DD`, with the date filled in, not *Unreleased*. Sections: *Added / Changed / Fixed / Security / Upgrade notes*;
   - any new `patches.txt` entries.

   Merge it.
3. **[M]** A release manager tags the merge commit:
   ```bash
   git checkout main && git pull --ff-only
   git tag -a v1.0.0 -m "v1.0.0"
   git push origin v1.0.0
   ```
4. **[M]** The `Release` workflow (4.2) runs the tests, then publishes. If it fails before the "Publish snapshot" step, nothing reached customers: fix the problem, delete the tag, and tag again. If it fails after that step, see 4.3.
5. **[M]** Check the result:
   - the distribution repo's `version-16` head is "Release v1.0.0";
   - the release has 3 assets: `.tar.gz`, `.bundle`, `SHA256SUMS`;
   - after downloading them, `sha256sum -c SHA256SUMS` passes;
   - the archive contains no `.github/`, `CLAUDE.md` or `docs/PUBLISHING_RUNBOOK.md`.
6. **[M]** Deploy to the Frappe Cloud QA bench group (*Update Available → Deploy*), update the QA site, and run a smoke test: Test Connection, Sync Accounts, Refresh Balances.
7. **[M]** Tell customers (7.6).
8. **Hotfix:** fix on `main`, then release a PATCH the same way. If `main` already holds unreleased work, cut `hotfix/1.0.x` from the tag, fix there, bump the version and CHANGELOG, tag `v1.0.1` on that branch, and merge back to `main`. The workflow accepts tags on `main` and `hotfix/*` only.
9. **Rollback:** never rewrite `version-16`. Publish a new PATCH that reverts the change. A customer who must go back right away follows the rollback steps in the customer guide (E.3).

### 4.2 The release workflow (`.github/workflows/release.yml`)

Trigger: a pushed tag matching `v[0-9]+.[0-9]+.[0-9]+`. It runs as two jobs.

1. **Tests:** calls `ci.yml` (install on Frappe v16 and ERPNext v16, run the app's tests). Publishing only starts if it passes.
2. **Publish:**
   1. Stops with a clear error if `DIST_PUSH_TOKEN` is not set.
   2. Checks that:
      - the tag equals `v` + `__version__`;
      - the tagged commit is on `main` or a `hotfix/*` branch;
      - `CHANGELOG.md` has a dated `## [X.Y.Z] - ` entry (not *Unreleased*).

      It takes that entry as the release notes.
   3. `git archive` builds `open_banking_integration-vX.Y.Z.tar.gz`, leaving out the `export-ignore` files.
   4. Clones the distribution repo's `version-16` branch, replaces its contents with the archive, commits "Release vX.Y.Z", tags it, and pushes both.
   5. Writes `open_banking_integration-vX.Y.Z.bundle`, a git bundle of `version-16` and the tag, for offline customers.
   6. Writes `SHA256SUMS`, then creates the GitHub Release on the distribution repo with all three files.

It only needs `contents: read` on the development repo. Everything written goes to the distribution repo through `DIST_PUSH_TOKEN`.

### 4.3 If the workflow fails after publishing

- **Failed after the push to `version-16`, before the GitHub Release:** the code is live for customers. Do not re-run the whole workflow, because the commit and tag already exist. Build the bundle and checksums by hand from the distribution repo and create the release with `gh release create`.
- **Wrong code published:** release a new PATCH (4.1 step 9). Never force-push or delete tags in the distribution repo.

---

## 5. Frappe Cloud distribution

### 5.1 Customer prerequisites (all mandatory)

- A Frappe Cloud account with a **payment method**. Private bench groups are not available on trial.
- A **private bench group** on **Frappe v16** with **ERPNext v16**. HRMS is optional and only needed for paying Expense Claims.
- A site in that bench group. Sites start at the USD 25 plan.
- A GitHub account. Needed for method A only.

### 5.2 Method A: customer adds the app from GitHub (self-service; confirm in dry run)

Bankopen:
1. **[M]** Distribution repo *Settings → Collaborators and teams → Add people*: the customer's GitHub username, role **Read**.
2. **[M]** Record it in the access register (7.8).

Customer (customer guide A.2 and A.3):
1. Open the bench group, go to **Apps**, click **Add App**, then **Add from GitHub**, then **Connect To GitHub**, and authorise.
2. Choose the `bankopen` org, the `open_banking_integration` repo, and the `version-16` branch. Click **Validate App**, then **Add App**.
3. Click **Update Available** (or **Deploy**), select the site, and click **Deploy and update**.
4. On the site, go to **Apps**, click **Install App**, and choose **Open Banking Integration**.

Risk to confirm in the dry run: Frappe Cloud lists repos through GitHub App installations the user's GitHub token can see. A pending Frappe Cloud change (frappe/press#7627) checks installations against the team's own GitHub token. It is not certain an outside collaborator sees the Bankopen org installation. If not, use method B.

### 5.3 Method B: Bankopen-assisted add (fallback)

1. Customer: invite a **Bankopen deployment account** (a dedicated Frappe Cloud login using a shared team mailbox, not a person's) to their Frappe Cloud team, with access to the bench group.
2. Bankopen engineer: in the customer's bench group, run **Add App → Connect To GitHub** as the **release machine user**, which only has access to the distribution repo. Add `open_banking_integration` on branch `version-16`, deploy, and install on the site.
3. Customer: remove the Bankopen account from the team.
4. Dry run must confirm: later **Update Available / Deploy** keeps working after the Bankopen member is removed, because deploys use the org's GitHub App installation rather than the member.

### 5.4 Frappe Cloud dry run (mandatory, once, using the 2.4 QA team)

1. Try method A with a test GitHub user who is only an outside collaborator. Record whether the Bankopen org and repo appear.
2. If A fails, do method B, remove the Bankopen member, then publish an RC or patch to `version-16` and confirm *Update Available → Deploy* still works.
3. Confirm that **Deploy and update** runs migrations: a field added in a test release appears on the site.
4. Confirm the app validates with the new `[tool.bench.frappe-dependencies]` table. Try 2.1 #8 here as well, if wanted.
5. Find the bench's **outbound IP**. From the bench group's SSH access, run `curl -s https://api.ipify.org`; otherwise ask Frappe Cloud support. Confirm it is the IP Open sees.
6. Update section A of `INSTALLATION.md` and this section to match the result.

### 5.5 Frappe Cloud updates (existing customers)

When the release workflow moves `version-16`, the customer's bench group shows **Update Available**. The customer clicks **Deploy**, selects the sites, and runs **Deploy and update**. Frappe Cloud has no tag or commit pinning for custom apps in its docs; customers get the branch head, so `version-16` must only ever hold released code.

### 5.6 Frappe Cloud IP whitelisting

- Open whitelists the **outbound IP of the Frappe Cloud server** that runs the bench group.
- If Frappe Cloud moves the bench group to another server, the IP changes and API calls fail until Open updates the whitelist.
- **[O]** Customers who need a stable IP can use a Frappe Cloud dedicated server.

---

## 6. Self-hosted distribution

### 6.1 Customer prerequisites (all mandatory)

- A production Frappe **v16** bench with **ERPNext v16**, set up with `bench setup production` (supervisor and nginx), or an equivalent Docker deployment.
- Shell access as the bench user.
- A **static outbound IP**, and outbound HTTPS to `banking-api.open.money`.
- The scheduler enabled on the site.

### 6.2 Access: per-customer deploy key (recommended)

1. The customer generates a key on the bench server and sends Bankopen **only the `.pub` file**. Exact commands are in the customer guide, B.1.
2. Bankopen adds it to `bankopen/open_banking_integration`:
   - go to *Settings → Deploy keys → Add deploy key*;
   - title it `<customer> <server> <YYYY-MM-DD>`;
   - leave **Allow write access unticked**.
3. Record it in the access register (7.8).
4. Revoke it by deleting the deploy key. Deploy keys do not expire; review the register quarterly.

A deploy key belongs to one repository and cannot be reused across repositories. If a customer sends a private key by mistake, do not use it: ask them to generate a new pair and delete the exposed one.

### 6.3 Offline alternative (O)

Send the customer the release's `.bundle` and `SHA256SUMS` over an agreed secure channel. Use the customer's SFTP or a time-limited download link; never a public link. Install and update steps are in the customer guide, B.3 and E.2.

### 6.4 Docker deployments (O)

Customers on `frappe_docker` build a custom image that includes the app. They pass the deploy key as a **build secret**, never inside the image or `apps.json` in plain text. Follow the current `frappe_docker` custom-image documentation; this runbook has not checked those steps.

---

## 7. Customer installation workflow (per customer)

### 7.1 Intake: what to collect before granting access

Record these in the customer's onboarding ticket. Never collect passwords, API secrets or private keys.

| Item | Frappe Cloud | Self-hosted |
|---|---|---|
| Company name and technical contact (name, role) | Yes | Yes |
| Channel | Method A or B | Deploy key, offline bundle, or Docker |
| Frappe Cloud team name, bench group name, site URL | Yes | No |
| GitHub username, for method A | Yes | No |
| `bench version` output (must be Frappe 16 and ERPNext 16) | Bench group shows it | Yes |
| HRMS installed (needed to pay Expense Claims) | Yes | Yes |
| Deploy key **public** half (`.pub`) | No | Deploy-key channel |
| Outbound public IP | From A.5 of the guide | Server's static IP |
| Separate test site with sandbox keys wanted (guide C.8) | Optional | Optional |

### 7.2 Workflow

| # | Phase | Owner | Customer guide | Runbook | Done when |
|---|---|---|---|---|---|
| 1 | Contract and licence accepted | Sales | No | No | Signed |
| 2 | Intake complete | Onboarding with the customer | 0 | 7.1 | Every row of 7.1 filled for the chosen channel |
| 3 | Production Sub-Merchant ID and keys issued through Open's secure process. Never by plain email or chat | Open onboarding | No | No | Customer confirms receipt |
| 4 | Customer guide sent | Onboarding | Whole guide | 8 | Customer has the PDF or portal link |
| 5 | Code access granted and logged | Release manager | No | 5.2, 5.3, 6.2 or 6.3; 7.8 | Register row added |
| 6 | App installed | Customer, or Bankopen for method B | A.3 / A.4 or B.1 to B.4 | 7.3, 7.4 | App appears under installed apps |
| 7 | Outbound IP whitelisted | Customer sends it; Open whitelists it | A.5 / C.2 | 5.6 | Open confirms |
| 8 | Scheduler on, credentials entered, roles assigned | Customer | C.1, C.3, C.4 | No | **Test Connection** says *Connected* |
| 9 | Bank accounts synced and linked; statements imported | Customer | C.5, C.6 | No | Balances match the bank; Bank Transactions appear |
| 10 | First payout, if payouts are used | Customer (maker and approver) | C.7 | No | A small payout is *Completed* with its Payment Entry |
| 11 | Go-live sign-off | Onboarding | No | 7.5 | Checklist done |
| 12 | Handover | Onboarding | D, E, Support | 7.6 | Customer is on the release notification list |

### 7.3 Frappe Cloud path, step by step

1. Customer confirms the prerequisites in 5.1. Their bench group must be on Frappe v16.
2. **Method A:**
   1. Release manager adds the customer's GitHub user as a **Read** collaborator (5.2) and logs it.
   2. Customer follows guide A.3: Add from GitHub, deploy, install on the site.
3. **Method B**, if A does not work for them or the dry run ruled it out:
   1. Customer invites the Bankopen deployment account (5.3).
   2. Bankopen adds, deploys and installs the app.
   3. Customer removes the account.
   4. Log it, including the date the account was removed.
4. Customer finds the outbound IP (guide A.5) and sends it. Open whitelists it.
5. Continue with phase 8 in 7.2.

### 7.4 Self-hosted path, step by step

1. Customer confirms the prerequisites in 6.1 and sends the `bench version` output.
2. **Deploy key:**
   1. Customer runs guide B.1 and sends the `.pub` file.
   2. Release manager adds it read-only (6.2) and logs it.
   3. Customer runs guide B.2: `bench get-app`, `install-app`, `enable-scheduler`, `restart`.
3. **Offline:**
   1. Release manager sends the latest `.bundle` and `SHA256SUMS` over the agreed channel (6.3) and logs it.
   2. Customer runs guide B.3.
4. **Docker:** as the deploy-key path, then guide B.4.
5. Customer sends the server's static outbound IP. Open whitelists it.
6. Continue with phase 8 in 7.2.

### 7.5 Go-live sign-off checklist

- [ ] Installed version matches the latest release (`bench version` or the site's **Apps** page).
- [ ] `developer_mode` is off, and `open_sandbox_enabled` is **not** set on the production site.
- [ ] Scheduler is enabled (`bench --site <site> scheduler status`).
- [ ] *Environment* is Production, and **Test Connection** says *Connected*.
- [ ] Every Open account is linked to the right ERPNext Bank Account, and balances match.
- [ ] Maker and approver are different users. No ordinary user holds both roles unless the customer accepts that in writing.
- [ ] *Log Request/Response Bodies* is off, or turned on knowingly, with a retention period set.
- [ ] Customer has a backup schedule and knows the update steps (guide E).

### 7.6 Updates for existing customers

For each release, after 4.1 step 6:
1. Send customers the CHANGELOG entry, with *Upgrade notes* and *Security* items at the top, and a link to guide section E.
2. Frappe Cloud customers: **Update Available → Deploy and update**. Self-hosted: guide E.2. Offline: send the new `.bundle` and `SHA256SUMS` (6.3).
3. For a release with a *Security* section, follow up with customers until they confirm they updated.

### 7.7 Offboarding (contract end)

1. Remove the customer's outside collaborator (method A) or deploy key (self-hosted) from the distribution repo.
2. Open revokes the customer's API keys and removes the IP from the whitelist.
3. Stop sending release packages.
4. Close the access register row with the date.

### 7.8 Access register

Keep it in a restricted internal sheet, not in any repo. One row per grant:

| Customer | Channel | Grant (GitHub username / deploy key title / bundle recipient) | Granted on | Granted by | Last reviewed | Revoked on |
|---|---|---|---|---|---|---|

---

## 8. Customer-facing documentation

- [INSTALLATION.md](INSTALLATION.md) is the guide customers receive. Customers cannot read the development repo, so publish it as one of:
  - a PDF sent at onboarding;
  - a page on Bankopen's documentation portal;
  - the copy included in every release archive and in the distribution repo. `.gitattributes` keeps it and drops this runbook.
- It assumes the distribution repo `bankopen/open_banking_integration` and branch `version-16`. Update it if either name changes.
- After the Frappe Cloud dry run, delete whichever of method A or B did not work from section A of the guide.
- The *Support* section of the guide still has a placeholder. Fill in Bankopen's support channel before the first customer.
