# UAE support — design notes

Status: **phases 1 to 4 built**: deployment, the country switch and the UAE
foundation, VAT codes on sales and purchases, bank details by currency, and
the VAT 201 return. Next: foreign-currency bank accounts, then Corporate Tax.
Nothing here changes a US company: the country is chosen once, when a
company's database is first seeded, and a US company sees exactly what it saw
before.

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

## The typical UAE service company

The shape these notes are built for, from a real one: VAT-registered, on the
mainland of one emirate, selling services mostly to businesses outside the
UAE (EU, UK, US), billed in USD (sometimes EUR or GBP) and paid by wire into a
**USD bank account**, with an **AED bank account** beside it for local costs.
Everything here stays general: nothing assumes one emirate, mainland or free
zone, or a particular company.

What that company needs, in order:

1. **Zero-rated exports of services.** Most of its sales are services to a
   business outside the UAE: zero-rated (VAT Decree-Law art. 31) when the
   recipient has no place of residence in the UAE and the service is not
   tied to real estate or goods in the UAE. The invoice is still a tax
   invoice, at 0%, and the sale goes in box 4 of the return, not box 1.
   Today an untaxed line cannot say whether it is zero-rated, exempt or out
   of scope: the VAT engine (phase 3) is what tells them apart.
2. **The AED figures on a foreign-currency tax invoice**: the VAT amount (and
   the total) in AED with the exchange rate used, beside the USD amounts.
3. **Foreign-currency bank accounts** (below).
4. **Reverse charge on imported services** (software subscriptions, foreign
   contractors): boxes 3 and 10.

## Foreign-currency bank accounts (a general feature)

Today the general ledger is single-currency (`currency.py`): documents carry
their own currency and rate, and a payment settles at its own rate with the
realized gain or loss on 6999. **A bank account has no currency.** For a USD
account on AED books that means:

- its balance shows only in AED, so it cannot be checked against the bank's
  USD statement, and reconciliation is impossible;
- a statement or feed imported in USD would be booked as if the figures were
  AED (3.67 times too small);
- a conversion between the USD and the AED account has no form that records
  both amounts at the bank's actual rate;
- a wire that arrives short of the invoice (intermediary bank fees) needs the
  difference posted to bank charges in the payment itself.

What it needs: a currency on a bank (and credit-card) account; the register,
reconciliation, imports and feeds in that currency, with the AED amount on
every ledger line beside it; a transfer between accounts in two currencies at
the rate the bank applied; receive-payment with a bank fee line; and a
period-end revaluation of foreign balances (near nil for USD under the peg,
real for EUR and GBP).

None of this is UAE-specific: a US company with a EUR account needs the same.
Like the tax-code engine, build it as a general feature first.

## Built (phase 3–4)

- **Sales VAT codes** (`vat_codes.py`): SR, ZR, EX, OS on invoice, sales
  receipt and credit note lines. The taxable flag still decides the money;
  the code says which kind of supply, and the two always agree. A new line
  follows the customer: zero-rated abroad, 5% in the UAE.
- **Purchase VAT codes**: SR (reclaimable, to 1250), RC (reverse charge, DR
  1250 / CR 2200), NV, BL (stays in the cost) on bills, bills from purchase
  orders, memorized bills and supplier credit notes. A new line follows the
  vendor: reverse charge abroad, 5% in the UAE.
- **Tax invoice and tax credit note** PDFs: both TRNs, VAT per line, a VAT
  summary by kind, the reason no VAT is charged, and on a foreign-currency
  invoice its VAT and total in AED with the rate.
- **Bank details by currency** on invoices (`bank_details_<code>` settings).
- **VAT 201** (`vat_return.py`, Reports): boxes 1a to 14 in AED, each box's
  documents, PDF and CSV. Its VAT is read from what each document posted to
  2200 and 1250, so it ties to the ledger to the fils. The app's own credit
  notes (a write-off, an early-payment discount) are out of scope, not sales.
- **Books Check** counts the reverse charge on 2200 for a UAE company.

### Known limits

- **Paying the FTA.** The sales tax "Pay" flow debits 2200 only. A UAE
  return settles 2200 against 1250: until a VAT settlement entry exists, post
  it by hand at the end of each period (DR 2200 / CR 1250 / CR bank, the net).
- **Bad-debt relief** (reclaiming the VAT on an invoice written off after six
  months) is not modelled: a write-off leaves the original VAT on the return.
- **Imports of goods** through customs (boxes 6 and 7) come from the customs
  declarations, not the books.
- **Expenses, cheques and card charges** carry no VAT code yet: a card-paid
  foreign service is entered as a bill to get its reverse charge.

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
5. **Designated zones.** A company in a free zone the Cabinet has made a
   designated zone treats some supplies of goods as outside the UAE. A setting
   on the company (and on a contact) that marks it as in one, read by the VAT
   codes for goods; services are unaffected. A mainland company leaves it
   off.
6. **Tax invoice rules (Executive Regulation art. 59)**: date of supply when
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
