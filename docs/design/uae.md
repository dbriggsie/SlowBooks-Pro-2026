# UAE support — design notes

Status: **phase 1 and 2 built** (deployment, the country switch and the UAE
foundation). Phases 3 to 5 are planned below. Nothing here changes a US
company: the country is chosen once, when a company's database is first
seeded, and a US company sees exactly what it saw before.

The [Canada notes](canada.md) found the same seams; this follows their
shape: one codebase, a country switch fixed at creation, and the tax engine
built as a general feature.

## The switch

`company_country` (`US` | `AE`), a setting written when a fresh database is
seeded with `SLOWBOOKS_COUNTRY=AE` (`scripts/seed_database.py`, the Docker
entrypoint runs it). The settings route refuses to change it. It picks:

| | US | AE |
|---|---|---|
| Chart | `chart_of_accounts.py` | `chart_uae.py` (same control numbers) |
| Home currency | USD | AED |
| Default tax rate | 0 | 5 (VAT) |
| Paper | Letter | A4 |
| Tax ID | Tax ID / EIN, as typed | TRN, 15 digits, checked |
| Address "state" | State, as typed | Emirate, one of seven, checked |
| Documents | INVOICE, Tax | TAX INVOICE / TAX CREDIT NOTE (once a TRN is set), VAT, both TRNs |

`app/services/country.py` holds every UAE rule the code reads; the browser
reads the same answers from `country_profile` in `GET /api/settings`, so no
form hard-codes a country.

## Built (phase 1–2)

- **Deployment.** `deploy/two-companies/`: a US and a UAE company on one
  Linux server, one PostgreSQL, a login and secrets per company, Caddy.
- **Country switch and seed**, as above.
- **AED everywhere.** The browser's money formatter and every PDF follow
  `home_currency`: an AED company reads "AED 1,234.50", never "$". A
  document in another currency still prints its own code.
- **The peg.** USD/AED is 3.6725 with no network call (the Bank of Canada
  feed publishes no AED); any other currency reaches AED through USD.
- **TRN and emirate**, checked and normalized on the company (Settings and
  first-run setup), customers and vendors. A contact abroad is left as typed;
  a new contact with no country is in the company's own.
- **Tax invoice basics**: the title, the supplier's and the customer's TRN,
  the company's country, VAT on the totals line.

## Phase 3 — the VAT engine (the large piece)

Today a document carries one tax rate, and tax on a purchase is added to its
cost (`purchase_posting.py`: right for US sales tax, wrong for VAT). UAE
needs:

1. **A VAT code on every line**: `SR` standard 5%, `ZR` zero-rated (exports,
   international transport, some education and healthcare), `EX` exempt
   (residential rent after first supply, bare land, local passenger
   transport, some financial services), `OOS` out of scope, `RC` reverse
   charge (imported services and goods). The code drives both posting and the
   return; the rate comes from the code, not the document.
2. **Recoverable input VAT**: a bill's or expense's VAT posts to 1250 VAT
   Recoverable, not into the cost. Blocked input tax (entertainment, motor
   vehicles available for private use) stays in the cost.
3. **Reverse charge**: the buyer accounts for both sides, Dr 1250 / Cr 2200,
   net nil when fully recoverable, and reports both on the return.
4. **The emirate of each sale** on the document (the supplier's establishment
   for most supplies), for boxes 1a–1g.
5. **Tax invoice rules (Executive Regulation art. 59)**: date of supply when
   it differs from the date of issue; per line the VAT rate and amount; the
   VAT total in AED with the exchange rate when the invoice is in another
   currency; a simplified tax invoice for retail or under AED 10,000.

Build it as the general "tax codes with components" feature the Canada notes
ask for, lapped on US books first.

## Phase 4 — the return

- **VAT 201 report**: boxes 1a–1g (standard-rated sales by emirate), 2
  (tourist refunds), 3 (reverse-charge supplies), 4 zero-rated, 5 exempt, 6–7
  imports, 8 totals; 9 standard-rated expenses, 10 reverse charge, 11 totals;
  12–14 net VAT due or refundable. There is no public filing API for a small
  business: the figures are typed into **EmaraTax**, so the report lays them
  out in the portal's order.
- **Pay the FTA**: the existing sales-tax "pay the government" flow, against
  2200 net of 1250.
- **FTA Audit File (FAF)** export.

## Phase 5 — Corporate Tax

- 9% on taxable income above AED 375,000 (0% below); Small Business Relief
  (revenue ≤ AED 3m, tax periods ending on or before 31 December 2026);
  qualifying free zone persons.
- The Corporate Tax registration number beside the VAT TRN.
- **Related parties and connected persons** marked on customers and vendors,
  and a report of transactions with them: a US LLC and a UAE company with one
  owner are related parties, and their dealings need to be at arm's length.

## Later

- **E-invoicing.** The UAE requires e-invoices (UBL "PINT AE") exchanged
  through an Accredited Service Provider; as announced, businesses under AED
  50m appoint one by about March 2027 and go live around July 2027. Check the
  dates with the FTA. This needs a contract with an ASP and is out of scope
  until then.
- **UAE payroll** if the company has staff: the Wage Protection System SIF
  file, end-of-service gratuity accrual (21 days' basic pay a year for the
  first five years, 30 after), GPSSA for UAE nationals. No income tax.
- **US-only screens hidden** for a UAE company (US payroll, W-2/941, 1099,
  Schedule C, state withholding).

## Before relying on it

A UAE accountant should check one quarter's VAT figures from the software
against the return they would file. The code can follow the rules; only
someone with the company's real transactions can confirm the result.
