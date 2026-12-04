# Data limitations

What the free data behind Atlas can and cannot tell us, and the biases left after the
mitigations. Read this before trusting a backtest number. Each section names the stage that
introduced the data; later stages add their own sections.

## Universe and S&P 500 membership (Stage 08)

The S&P 500 universe is rebuilt point-in-time from free Wikipedia tables: today's constituents
plus the change log, walked backwards (`atlas.data.universe.build_membership`). That removes
most **survivorship bias** (names that left the index are members on the dates they were in,
so a 2019 backtest sees AIV, CELG, ETFC, …, not today's list), but not all of it.

### What is left

1. **Delisted names have no free prices.** This is the largest residual survivorship bias.
   `members()` includes former members, but `tradable()` needs price history, and yfinance
   returns nothing for most acquired or bankrupt companies (SIVB in the Stage 07 fixtures).
   Those names drop out of the tradable set while they were still in the index, so the
   tradable universe leans towards companies that survived to today. A paid point-in-time
   price source (CRSP, Norgate) is the fix; it is out of scope (spec A3, free data only).
2. **The change log is incomplete before about 2015.** It has 0–7 rows a year before 2007,
   8–19 from 2007 to 2014, and 17–30 a year from 2015 (2016–2026 all ≥ 17), close to the
   real number of changes. Before 2015 some joins and leaves are missing, so membership drifts from the truth
   the further back you go. The backtest starts in 2018 (spec A7).
3. **Unknown start dates.** A member whose "added" row is missing gets the constituents
   table's "Date added" (only for names the log never mentions), else the index's inception
   date, 1957-03-04 (`SP500_INCEPTION`). Treat a 1957 start as "at least since the log began".
4. **Source errors are kept visible, not fixed.** A row the reconstruction cannot apply
   (an added name that is not a member just after, a removed name that already is, a cell
   that is not a ticker) becomes a `MembershipAnomaly`, is logged and changes nothing:
   at info if it is in the reviewed list `config/membership_anomalies.yaml`, else as a
   warning (a new anomaly in a refreshed log stands out). In the recorded snapshot (2026-10-27) there are **13 anomalies, all dated before
   2018-01-01** (a test pins this): mostly reused tickers and gaps before 2000, plus one
   anachronism (the log writes Under Armour's class C shares, added 2016-04-08 as `UA.C`,
   under their later ticker `UA`; so before 2016-12-07 the reconstruction gives the class A
   line `UAA` a start of 2016-04-08 instead of 2014-05-01, and `UA` a start of 1957).
5. **Ticker identity.** An instrument is identified by its latest ticker (FB is META in every
   year). Renames come from the manual list `config/ticker_changes.yaml` (22 entries, each
   with its source); a rename missing from it splits one company into two names, each a
   member for its own period (still correct membership, but two price histories). Every
   date there comes from the change log, an older log revision or the company's SEC filings;
   four (`sec-consistent`: WLP, TSO, IR, ANTM) are consistent with the filings, which do not
   name the first trading day outright. **Reused tickers** (the same ticker for two companies: DD for E.I. du Pont and for
   today's DuPont, T for AT&T Corp. and SBC/AT&T Inc., AGN, Q) cannot be told apart without a
   permanent security id: before the reuse, both companies share one symbol (one anomaly
   each, all before 2018).
6. **Effective date, not announcement date.** Membership on day D uses changes effective on
   or before D. S&P announces changes days earlier, so at D's decision time the change is
   known; but a strategy that trades the announcement (buy on announcement, before inclusion)
   cannot be tested, because announcement dates are not recorded.
7. **Sectors, names and exchanges are today's.** GICS sectors and sub-industries in
   `instruments` are the current classification, not point-in-time. GICS changed a lot
   (2018: Communication Services created from Telecom, Technology and Consumer
   Discretionary; 2023: payments companies moved to Financials), so sector-neutral or
   sector-tilted backtests before those dates use the later sectors. Former members have no
   exchange, and no sector from the source (the change log names the security only). The
   180 former members that have price bars get a sector from `config/former_sectors.yaml`: a
   list reviewed by hand against EDGAR SIC codes (Phase 2 checkpoint, 2026-11-13), **not from
   a data provider**, also as of now and not point in time. The other former members (no
   price bars) have no sector.
   `DataView.sector_data_is_point_in_time` is false, and `panel_sectors` exposes the same
   flag in the returned Series attributes. A consumer that cannot accept this bias can
   call `DataView.sector(symbol, require_point_in_time=True)` to fail before using the
   reference value. The fallback can misstate peer membership, fills, neutralised
   exposures and factor-risk attribution. Atlas has no verified, complete free,
   effective-dated GICS feed across the research universe. Public reclassification
   notices only cover selected changes. [S&P GICS dataset](https://www.marketplace.spglobal.com/datasets/gics-%2890%29?kw=%2525257bkeyword%2525257d)
   · [S&P and MSCI's selected 2018 reclassifications](https://press.spglobal.com/2018-01-11-S-P-Dow-Jones-Indices-And-MSCI-Announce-Select-List-Of-Companies-Changing-Due-To-Revisions-To-The-GICS-R-Structure-In-2018).
   `first_trade_date` / `last_trade_date` come from the prices in the lake **when the
   reference data was last refreshed**: null if prices were ingested later, and stale until
   the next `refresh_universe_reference`. `tradable()` reads `prices_daily` directly, so it
   never depends on them.
8. **One snapshot.** The fixtures record one day (constituents revision 1382178819, change
   log revision 1379179365). Re-running `refresh_universe_reference` on a later live snapshot
   rebuilds the whole history from that snapshot; Wikipedia edits can change past intervals.

### Liquidity filters

`tradable()` uses raw close and raw volume (Stage 07 `prices_daily`), bars known strictly
before the decision cutoff only. Alpaca's free IEX feed reports IEX-only volume (Stage 07
backlog), so ADV is understated for symbols served by Alpaca: a name can fail `min_adv_usd`
there while passing with Yahoo's consolidated volume.

## Prices (Stage 07)

- `prices_daily.adj_close` is the vendor's value at fetch time and embeds dividends and splits
  after the bar's date: it is **not** point-in-time. Use raw prices with `corporate_actions`
  (`atlas.data.prices.adjustment_factors`).
- Corporate actions are known from their ex-date bar; announcement dates are not captured.

## Fundamentals (Stage 09)

Fundamentals come from SEC EDGAR's free XBRL **companyfacts** API, stored **as filed**: every
filing that reports a period (the original 10-Q, the 10-K comparative a year later, a 10-Q/A)
is its own row in `fundamentals_facts`, and a query at `as_of` uses, per tag and period, the
latest filing that was public before the decision cutoff. So a **restatement** is seen only
from the moment the restating filing was accepted (JPM's 2012 10-Q/A cut Q1 2012 revenue from
26,712 M to 26,052 M on 2012-08-09; MSFT recast fiscal 2017 for ASC 606 in its 2017-10-26
10-Q), never earlier.

### What is left

1. **Knowledge time is the EDGAR acceptance time.** It comes from the submissions API
   (`acceptanceDateTime`, which is UTC: checked against EDGAR's 17:30 ET filing-date rule,
   Stage 09 artifacts). A filing accepted after 17:30 ET carries the next day's filing date
   but is public the same evening (AAPL's FY2023 10-K: accepted 2023-11-02 18:08 ET, filed
   2023-11-03). When a filing is not in the index, `available_at` falls back to the open of the
   first session after the filing date (conservative, at most a day late). SEC rewrites the
   submissions' history pages as filings leave `filings.recent`, so an archived page is fetched
   again when it no longer matches its index entry, and a filing whose companyfacts date falls
   between two pages' ranges is looked for in the other pages too (Stage 29 follow-up 7: before
   that, a sync lost the acceptance time of 10,573 facts in 178 old filings).

   **SEC's companyfacts can lag the filings.** On 2026-11-25, 24 current members had no fact
   filed since 2026-08-01 although their 10-Qs were filed, because SEC's own companyfacts
   answer stops early for them (Citigroup's us-gaap facts end at 2026-02-20). Most are
   multi-registrant utilities and REITs with operating partnerships: AEP, C, CMS, CNP, D, DLR,
   DTE, DUK, ESS, ETR, EVRG, EXC, FE, FRT, LNT, MAA, NEE, PCG, PLD, PPL, REG, SO, SRE, VMRK.
   Their point-in-time fundamentals stay at the last quarter SEC published, flagged `stale` by
   `fundamentals_detail` once older than the staleness limit. Reading the filings' own XBRL
   would fill the gap (Backlog).
2. **Former members need a reviewed CIK.** EDGAR's `company_tickers.json` lists current
   registrants only, and an old ticker may now belong to another company (APC is now ARKO
   Petroleum, STI is now Solidion). `config/cik_overrides.yaml` pins a verified **CIK** for every
   S&P 500 member since 2015-01-01 that has left the index (242 names: 164 leavers since 2018,
   78 from 2015–2017 added 2026-11-02; each checked against its own 10-K/10-Q filings during its
   membership; `build_cik_map` applies them). Two have none: First Republic Bank and Signature
   Bank filed with the FDIC, not the SEC, so they have no fundamentals. Members that left before
   2015 (before the default backfill start) are not covered. One change-log label is swapped:
   the 2016-01-19 removal of "ACE / Chubb" is Chubb Corp (acquired by ACE Ltd, which took the CB
   ticker), so `ACE` maps to Chubb Corp's CIK, while Yahoo's `ACE` ticker is another company.
   **Issuers that moved to a new CIK** (Stage 29 follow-up 4: a holding-company
   reorganisation or a new parent after a merger) keep their history under their `former`
   CIKs, each read up to its `until` date: ExxonMobil (2026), BlackRock (2024), Bunge (2023),
   APA (2021), Viatris / Mylan (2020), Disney (2019), Cigna (2018), Broadcom (2018, 2016),
   Linde / Praxair (2018), DuPont (2017), L3 (2017), TechnipFMC (2017), Alphabet (2015),
   Paramount (SKYD, 2025), and SanDisk's reused ticker (the SanDisk that left the index in
   2016). `until` is the day before the next CIK's first 10-K/10-Q (or the merger's close), so
   a former issuer that kept filing as a subsidiary (Apache, EIDP, TWDC Enterprises) adds
   nothing later; `since` drops a current CIK's filings from before the member took it (a
   merger shell's reports: Upjohn's before Viatris, Linde plc's, TechnipFMC's, Paramount
   Skydance's). The list was found by comparing each member's first 10-K/10-Q with the start
   of its S&P 500 window; a CIK change within the first months of a window would not show
   there. Twenty-First Century Fox (TFCF, TFCFA) had no CIK and now has one. A former
   issuer's filings are fetched with the same rules (facts, MD&A text, earnings events), and a
   filing listed under two CIKs (co-registrants) is read once.
3. **Coverage depends on the tag list.** Standardised concepts are defined in
   `config/xbrl_map.yaml` as fallback lists of us-gaap/dei tags. A company that reports a line
   under a tag the map does not list gets **NaN** for it, never a guess; so does a business
   that has no such line (a bank has no gross profit, operating income, capex or R&D tag, so
   its gross margin, operating margin and FCF are NaN). A bank that tags no total revenue gets
   net interest income + noninterest income (its `RevenueFromContractWithCustomer…` tag covers
   fee income only). Total liabilities is NaN for filers that
   report only "liabilities and equity". Total debt adds long-term debt (with its current
   portion) and short-term borrowings; leases are not included.
   Within one period the first tag in the list wins, even if a later tag was filed later: a
   restatement filed under a different tag than the original is not picked up.
4. **Only non-dimensional facts.** companyfacts carries company-wide values, not segment or
   share-class (**dimension**) breakdowns; multi-class companies may lack the cover-page share
   count (then `CommonStockSharesOutstanding` from the balance sheet is used). When neither is
   fresh, the factor library (Stage 16) takes the latest **weighted-average basic shares**
   (`shares_weighted_average`, an `average` concept: the quarter's average, never summed) as
   the count for the market cap, and flags it (`shares_source = "average"`). It is an
   approximation (an average over a quarter or a year, about a percent off the count; for a
   multi-class company it covers every class, so each listed class carries the whole
   company's cap, as Alphabet's two tickers already did). About 1% of filed averages are in
   thousands or millions of shares (KO, COP, MCD): an average is used only within a factor of
   3 of TTM net income / TTM EPS (`share_count_fallback_max_ratio`). Berkshire is excluded
   (its average is in class-A equivalents). Added in the Phase 2 checkpoint (2026-11-13); at
   2024-01-31 it gives 25 more members a market cap and 13 still have none: 4 without a recent
   price, and Visa, Berkshire, BlackRock, Exxon, Constellation, Bunge, Skydance, Airbnb and
   Molson Coors (no usable count, or an average that net income / EPS cannot confirm).
5. **Derived quarters.** Cash-flow lines are reported year-to-date in 10-Qs and many companies
   report the fourth quarter only inside the fiscal year. Discrete quarters are therefore
   derived (H1 − Q1, 9M − H1, **Q4** = FY − Q1..Q3). A derived EPS quarter is approximate
   (share counts change during the year). TTM is the fiscal year at a fiscal year end, else
   four contiguous quarters; a metric whose period ended more than 400 days before `as_of`
   (`max_staleness_days`) is NaN.
6. **Ratios use simple definitions.** ROE and ROA divide TTM net income by the latest equity
   and assets (not averages); a ratio with a missing or non-positive denominator (negative
   equity) is NaN. EBITDA (Stage 16's net debt / EBITDA) is TTM operating income + TTM
   depreciation & amortisation (`depreciation_amortization`: the cash-flow statement's total,
   else depreciation + amortisation of intangibles when both are tagged); a company that tags
   neither has no EBITDA, never EBIT alone.
7. **Facts dated after their own filing are left out.** A period cannot end after the report
   that states it, so such a fact is a filer error (AAL's 10-Q of 2026-07-23 dates its cover
   share count 2027-07-17; as the "latest" balance it would have hidden every later one).
   `known_facts` drops it rather than guess the intended date, and the quality report lists it
   (`fundamentals_period_after_filing`, a warning). On 2026-11-02 the lake held 75 such facts
   in 35 symbols (added in the Phase 1 checkpoint).
8. **Receivables need a re-ingest.** Stage 29 added the concept
   `accounts_receivable` (`AccountsReceivableNetCurrent`, else `ReceivablesNetCurrent`) for the
   fundamental analyst's receivables red flag. Only mapped tags are stored, so a lake ingested
   before it has no receivables rows until its fundamentals are re-ingested from the archived
   companyfacts (offline, `refresh=False`), and the check reads NOT EVALUATED there. The main
   lake was re-ingested on 2026-11-18 (68,846 rows, 609 of 742 symbols; banks and insurers tag
   none, so their check stays NOT EVALUATED).
9. **MD&A text: extracted by headings, documents not archived** (Stage 29 follow-ups 2 to 5,
   `filing_text`). The MD&A of each 10-K is its Item 7, and of each 10-Q its Part I Item 2,
   cut out of the document's text by its headings. It is the longest section that runs:
   - from an "Item 7" (or "Items 7. and 7A.") heading to the next "Item 7A" or "Item 8"
     heading, or a later item's (9, 9A–9C, 10–16) or "Part III"/"Part IV"; a "Part II."
     prefix is allowed (Expedia);
   - or from an "Item 2" (or "Items 2 and 3") heading followed by "Management…" (a "Part I,"
     prefix allowed) to the next "Item 1" with its statements' title, "Item 3", "Item 4",
     "Part II" or one of Part II's titled items (Legal Proceedings … Exhibits). A bare "Item 2."
     line is also Part II's "Unregistered Sales …" entry, and banks file their statements
     after the MD&A.

   An auditor's-report heading, the signatures and the exhibit index also end it. An item and
   its title may be separated by ".", ":", "/", "|" or a dash (AIG). Some lines that look like
   an end heading are not one, and the section goes on past them:
   - a bulleted entry, or a contents entry (a page number at its end or on the next line);
   - a link to part of an item ("Item 8. … – Note 5");
   - a line that goes on with the sentence before it ("… included under" / "Item 8."; a line
     ending in a comma; a word per line, "under" / "ITEM" / "8" / "of");
   - a line holding a closing quote (a quoted cross-reference), or naming another document
     ("Part II, Item 7. MD&A … in the 2015 Annual Report");
   - the line right under a combined heading ("Item 7." / "Item 7A.").

   A start heading that goes on with the sentence before it is no heading either (Morgan
   Stanley's "… in Part II," / "Item 7."). Filers' misspellings ("Managment", "Mangement") and
   an "ITEM" on a line of its own ("ITEM" / "7A. Quantitative …", SolarEdge) are read.

   When the filing has no such heading, its own MD&A heading is used. Such layouts include
   annual reports with a cross-reference index (JPMorgan, Bank of America, GE), a misnumbered
   item (Axon), and a heading run into its first paragraph and marked "(MD&A)" or ", or MD&A,"
   (GE's and JPMorgan's 10-Qs, Avery Dennison); a heading followed by a bare page number is a
   contents entry, not a start (Entergy, AEP). When the item names the sections that make up
   the MD&A ("Reference is made to the sections entitled “2014 Overview …,” “Results of
   Operations,” …", Comerica; "set forth in Exhibit 13 hereto under “Results of Operations,” …",
   Emerson FY2015; "set forth under “Management's Discussion …” in the Annual Report", Sempra),
   the MD&A runs from the first of those titles standing as a heading (not a contents entry,
   not itself an end heading) to the statements, in the same document after the item or in
   the EX-13/EX-99 exhibit, where nothing longer is found. An MD&A shorter than `short_mda_chars` (15,000)
   is taken as a page of pointers. It gives way to a longer section under a later MD&A heading
   of the same document (Southern Company's combined MD&A). Failing that, when it points to the
   annual report ("incorporated … by reference", Exhibit 13), it gives way to a longer MD&A in
   an EX-13 or EX-99 exhibit (Clorox, Wells Fargo's "Financial Review", U.S. Bancorp, Total
   System Services). A filing whose headings follow none of these forms is stored with status
   `not_found` (or `by_reference`) and no text, and the going-concern check then reads the
   latest filing whose MD&A was found, or NOT EVALUATED.

   On the main lake (2026-11-25, follow-up 7): 30,954 filings of 745 symbols filed since 2015
   (7,739 10-Ks, 23,215 10-Qs), all with an MD&A, including the issuers' former CIKs (item 2
   of the fundamentals list) and Twenty-First Century Fox. In follow-up 5 **every stored
   filing was re-extracted** from its fetched documents with the final rules; 533 rows changed
   and were reviewed by kind, 131 of them rows stored by earlier code. Over-run markers (text
   that only follows an MD&A: signatures, later items, the exhibit index) fell from 181 rows
   under the follow-up 4 rules to 14, all cross-references inside real MD&As. Limits that remain:
   - A section is cut by headings: a filer whose MD&A ends with no end heading, statement,
     auditor's report, later item, signatures or exhibit index after it would still run on;
     the marker scan of the 30,927 filings found none, but a run-on without a marker would
     not show in it.
   - Combined filings of several registrants (Southern Company, Entergy, AEP) hold one MD&A
     per registrant; the longest is kept, which is not always the parent's.
   - Where an item names sections ("Financial Overview", Total System Services), all of them
     are read, from the first that stands as a heading.

   The documents (1.5–8 MB of HTML each) are not kept under `raw/`: each row keeps the
   document's URL and SHA-256, and a change to the extraction needs the documents fetched
   again (delete the rows to refetch).

## Macro (Stage 10)

US macro series come from FRED, and their history **as it was known** comes from ALFRED, the
St. Louis Fed's archive of past **vintages** (`atlas.data.macro`). Every stored row is one value
of one observation in one vintage, so a backtest sees the first release of a statistic until a
revision was published, then the revised value (`Macro(lake).pit(series_ids, as_of, lookback)`).

### What is left

1. **Release times are scheduled times, not posting times.** A release series is known from
   its vintage's `realtime_start` date at the `release_time` in `config/macro.yaml` (for
   example CPI 08:30 New York). ALFRED records dates, not times, so the time is the publisher's
   scheduled one (the later one where it has varied: core PCE 10:00). With the default 08:00
   decision time a statistic released that morning is first used the next day. FEDFUNDS has no
   fixed posting time and is taken at 17:00.
2. **Market series use a fixed rule, not the vintage.** Treasury yields, credit spreads and VIX
   are known `obs_date` + 1 calendar day at 06:00 New York (`market_lag_days`,
   `market_available_time`), even where FRED posted the value later (Friday's yield appears on
   FRED on Monday; the quote itself was public on Friday). The close of day D (VIX at 16:15,
   Treasury yields and ICE spreads published that evening) is public by then, so it is used at
   the 08:00 decision of D + 1. The time must stay before the decision time: a value must be
   known *strictly before* the cutoff, so one available at 08:00 would wait until D + 2.
   Revisions of a market value wait for their own vintage.
3. **Credit spreads have three years of history.** ICE licensing limits FRED to the last
   three years of the ICE BofA option-adjusted spreads (`BAMLH0A0HYM2`, `BAMLC0A0CM`): data
   starts **2023-10-30** and ALFRED has no older vintages. A 2018+ backtest has no free
   HY/IG spread before late 2023; a 10-year z-score of them is NaN for years.
4. **Before ALFRED's first vintage, history is "known from the first vintage".** A series'
   oldest observations carry the date of its first archived vintage (DGS10's archive starts
   2005-06-28; CPIAUCSL's 1972-07-21), which is later than the real release, so they look
   unavailable before that date. Ingestion reads every vintage from `vintage_start`
   (1776-07-04 = all) and observations from `observation_start` (2000-01-01).
5. **Licensed or delayed series.** FRED posts University of Michigan sentiment (`UMCSENT`)
   with a delay under its licence; the vintage dates reflect FRED's posting, so the model sees
   it later than subscribers did (conservative, never early).
6. **Units are FRED's.** Values are stored in each series' own units (`macro_series.units`):
   percent for yields, spreads and rates, index levels for prices and activity, thousands of
   persons for payrolls, millions or billions of USD for balance sheets and money. The
   transforms (`yoy_pct`, `annualized_3m_pct`, `curve_slope`, `real_rate`) return percent or
   percentage points; `zscore` is unitless and needs 5 of its 10 years of history.
7. **Missing values.** FRED's "." (a holiday, no quote) is stored as NaN; such an observation
   is left out of point-in-time results, and a later vintage that blanks a value hides the old
   one.
8. **What the macro economist (Stage 33) sees of this.** Its dashboard shows "no value known"
   for the ICE BofA spreads on every day before late 2023 (item 3), so in a 2018–2023 backtest
   its credit picture rests on NFCI, the HYG/LQD moves and the news, never on the spreads. Its
   sector tilts may only name sectors of today's S&P 500 members (`agents.macro.sector_universe`;
   sectors are today's, item 7 of the universe section). Its market news is the untagged and
   `data.news.market_symbols`-tagged articles only (a macro story tagged with one stock is not
   seen), and its event calendar knows FOMC, CPI and payrolls only (Stage 12's macro calendar:
   no PCE, GDP, ISM or retail sales dates). The regime it reads is Stage 21's, passed in by the
   fund graph; the recorded 2020-03-16 fixture stores that regime (`regime.json`) instead of
   the prices of every member it was computed from.

## News (Stage 11)

Company and market news come from Alpaca's news API (the Benzinga feed, history from 2015) with
Yahoo Finance as a recent-only fallback (`atlas.data.news`). Each vendor article is stored once
in `news`, keyed by `<provider>-<vendor id>`, and an agent cites it as `news:<article_id>`
(`News(lake).pit(symbol, as_of)`), an id that does not change when the news is re-ingested.

### What is left

1. **Only the headline and summary are stored.** Article bodies are never requested
   (`include_content=false`) and summaries are cut to 1000 characters, for copyright and size.
   An agent reasons from headlines and summaries, not full text. Yahoo items have no summary.
2. **First-seen revisions and legacy timestamps.** New ingests date the first fetched
   headline and summary no earlier than the vendor's `updated_at` time when supplied. A known
   original remains visible until a later recorded correction becomes available. Legacy
   tables can still contain a first-seen revision backdated to publication. For example,
   the Stage 31 recorded lake includes one such row whose update follows the decision
   cutoff. Recovering a first version requires an original archive. Existing rows and
   recorded fixtures have not been rewritten.
3. **Yahoo is recent only and found by search.** The fallback serves whatever Yahoo's search
   API still lists (about the last days to weeks), so a historical backfill without Alpaca keys
   holds almost no history. yfinance's `Ticker.get_news` endpoint answered HTTP 404 in
   October 2026, so the adapter uses the search API, whose results are kept only when Yahoo
   tagged them with the ticker. Without `ALPACA_API_KEY_ID` / `ALPACA_API_SECRET_KEY`, news
   ingestion runs on Yahoo alone and logs `news.alpaca_unavailable`.
4. **Candidates are the vendor's tags.** News about a ticker means articles the vendor tagged
   with it; an untagged article that names the company is missed. A headline "names" the
   ticker only through the symbol (`$AAPL`, `(AAPL)`, `NASDAQ:AAPL`, or a bare symbol of three
   or more letters), never the company name, so most Benzinga headlines score as tag-only
   (relevance 0.5 rather than 1.0).
5. **Roundups are dropped.** An article tagged with more than 10 tickers is a roundup ("12
   stocks to watch") and is left out for a ticker unless its headline names that ticker.
6. **Duplicates are hidden at query time.** The same story from two sources, or re-published,
   is one story when the copies are at most 48 hours apart and their normalised content hashes
   match or their headlines score at least 92 (rapidfuzz ratio). The earliest-known copy is
   kept and later copies are hidden, using only articles known at `as_of` among the ones the
   query considers (those tagged with the ticker, or the market-wide ones), so a duplicate
   never hides news based on the future. A vendor id stored twice (a re-dated article) is
   cited once, from its earliest version. Both copies stay in the table. Differently worded
   reports of one event (below 92) count as separate articles.
7. **Market-wide news** is untagged news or news tagged with SPY or QQQ (`market_symbols`); it
   is only as broad as the vendor's tagging.
8. **Stored text holds HTML entities.** Alpaca sends headlines and summaries with entities
   (`&#39;`, `&#34;`, `&amp;`) and they are stored as sent; an agent reads them as they are
   (found in Stage 31's AAPL fixture). Decoding them at ingest is in the Backlog.

## Events and sentiment (Stage 12)

Corporate and macro events come from free sources (`atlas.data.events`): earnings dates from
EDGAR filing timestamps (an 8-K with item 2.02, or a 10-Q/10-K when no such 8-K came in the 60
days before it), optional scheduled earnings dates from Yahoo, ex-dividend dates from the
`corporate_actions` table, FOMC decisions from `config/macro_calendar.yaml` and CPI / payroll
release dates from FRED's release calendars. News sentiment is a numeric baseline from the
Loughran-McDonald word lists (`atlas.data.sentiment`). Query them with
`Events(lake).upcoming(as_of)` / `.past(symbol, as_of)` / `.reactions(symbol, as_of)` and
`Sentiment(lake).at(symbol, as_of)` / `.daily(...)`.

### What is left

1. **Earnings are known from the filing, not the press release.** An earnings event becomes
   known at the 8-K's EDGAR acceptance time, usually minutes after the press release (AAPL:
   16:30 ET both). A company that releases before the open but files the 8-K during the session
   gets `time_of_day` `unknown`; its reaction still starts that session. A filing without an
   acceptance time is skipped, and an 8-K item 2.02 for anything other than quarterly results
   (a guidance cut such as AAPL's 2019-01-02 letter) counts as an earnings event.
2. **Scheduled earnings dates come from live snapshots; earlier ones are estimated.** No free
   source keeps the history of announced dates, so Yahoo's dates exist only from the first
   snapshot the lake holds (each snapshot is kept; a query uses each symbol's latest one). Where
   no current scheduled date exists (any backtest before the snapshots), `upcoming` gives an
   **estimated** date (`source` `estimated`): a known report date plus 52 weeks, falling more
   than 20 days after the latest known report, computed only from reports known at `as_of`
   (AAPL: estimated 2024-05-02 and 2019-01-31 against real 2024-05-02 and 2019-01-29). It takes
   the time of day of the report it is projected from. Companies that move their reporting week
   are a few days off; a first-year company has no estimate. Yahoo's consensus estimates are not
   stored (paid-estimate data is out of scope).
3. **Macro schedules: known from 1 January, then from snapshots.** A scheduled FOMC, CPI or
   payroll date in year Y is treated as known from 00:00 New York on 1 January Y (the real
   schedules are public months earlier, so a December query does not see a January event).
   FRED keeps no history of its release schedule, so every ingest also keeps a snapshot: a
   future release date first seen at an ingest is known from that ingest at the earliest, and a
   stored future date that FRED stops listing (moved or cancelled) is withdrawn from that
   moment. Before snapshots existed, FRED's actual dates are all we have: for the 2025 federal
   shutdown (delayed, cancelled and rescheduled BLS releases whose announcement times cannot be
   verified; BLS refuses automated clients) `config/macro_calendar.yaml › schedule_disruptions`
   makes every CPI and payroll release from 2025-10-01 to 2025-12-31 known only at its release
   time, never in advance. Unscheduled FOMC decisions (2020-03-03, 2020-03-15) are known only at
   their statement time; the cancelled 2020-03-18 meeting disappears at 17:00 ET on 2020-03-15.
   Notation votes and calls without a policy statement are not events. The YAML covers
   2015-2027 and must be extended each year.
4. **FRED revision-only days are dropped.** FRED's release calendar also lists days on which a
   release only revised data (CPI seasonal factors each February until 2024; payroll benchmark
   previews such as 2024-08-21). A date counts only when the headline series (CPIAUCSL, PAYEMS)
   first published a month's value that day, or when it lies after the last such day
   (scheduled). Release times are BLS's scheduled 08:30.
5. **Ex-dividend dates: seen on the ex-date, or scheduled from Yahoo.** Stage 07 records an
   action from its ex-date bar (declaration dates are not captured), so a past ex-dividend is
   known only once it happened. Yahoo's calendar also gives the next ex-dividend date, stored as
   a scheduled event from its snapshot and dropped once the actual ex-date is seen; before the
   first snapshot there is no upcoming ex-dividend date.
6. **The earnings surprise is a price proxy.** No consensus estimates are used: the reaction is
   the gap (`open(D0) / close(D0-1) - 1`), the open-to-close return and its excess over SPY,
   and the 3-session buy-and-hold return over SPY (market-adjusted, beta 1). Prices are raw bars
   adjusted inside the window for splits and dividends. A reaction is known only after its
   window closes, and an event without every bar of the window (symbol and SPY) has none.
7. **The lexicon is a fixed method.** The Loughran-McDonald lists are applied as they stood in
   each article's publish year (17 words removed in 2020 still count in earlier news; all
   additions date from 2009-2014). Scores use headlines and summaries only; negation is handled
   only for positive words (no/not/none/neither/never/nobody up to three words before), sarcasm
   and context not at all, and many market words are neutral in the lists ("beats", "surge",
   "record"). The lists are free for academic research only, so they are downloaded into the
   gitignored lake (`download_lm_lexicon` → `data/reference/`), never committed. A symbol with
   no news has no score (NaN), never 0.
8. **Social posts are optional and build history only from storage.** StockTwits and Reddit
   posts (off by default) can be stored (`ingest_social_posts` → `social_posts`) and read point
   in time (`Social(lake).evidence`); their free APIs serve recent posts only, so a backtest
   sees only posts stored before its dates. Reddit's public search is rate-limited and
   StockTwits may refuse automated clients; a failing provider is recorded and skipped.
   The sentiment analyst (Stage 32) reads them only when `data.sentiment.social.enabled`;
   with the default (off) its `get_social_posts` says so, and no post history has been
   recorded in the main lake, so every backtest's crowd mood comes from the news alone.
9. **Short interest is a stub.** No short-interest source is connected (paid data,
   Backlog); the sentiment analyst's `get_short_interest_proxy` always answers
   "unavailable", so short-side crowding is never measured.
10. **Relevance is the vendor's tags, so off-topic articles carry weight** (seen in Stage 32's
    main-lake check, `stages/stage-32-sentiment-analyst/artifacts/real-lake-check.txt`). An
    article tagged with the ticker gets relevance 0.5 even when it is about another company,
    and 1.0 when its headline names the ticker, even in a multi-ticker trading memo (Stage 11
    drops an article with more than 10 tags only when its headline does not name the
    ticker). On AAPL 2024-05-01 the heaviest article (lexicon
    +1.00, 4% of the weight) was "Market Clubhouse Morning Memo … (Trade Strategy For SPY,
    QQQ, AAPL, MSFT, …)"; on 2020-03-16 a Starbucks and a Nike store-closure story carried 6%
    and 5% of AAPL's weight. Recent articles weigh most (half-life 3 days), so one such story
    can move a thin name's baseline. The analyst reads the articles and may leave the ±0.3
    band only by citing them (the anchoring validator).
11. **The percentile is against the stock's own history only.** The level item ranks today's
    baseline among the stock's last 90 sessions (mid-rank, at least 20 sessions with
    articles); there is no cross-sectional percentile against the universe (Backlog). A
    thinly covered stock whose articles all score 0 (VRSN 2024-05-01: 32 of 90 sessions with
    articles, every one +0.00) sits at percentile 50 with a standard deviation of 0, which says
    "no signal", not "neutral crowd". Before the news history (it starts 2015-01-01) and on
    the first sessions after it there is no percentile, and before the first price bar
    (2015-01-02) the price item says no return is known.

## Data quality and DataView (Stage 13)

Strategy and agent code reads data only through `DataView(lake, as_of)` (`atlas.data.view`): one
immutable, point-in-time door to prices, returns, ADV, fundamentals, macro, news, sentiment,
social posts, events, the universe and instruments. Every result is checked again against the
cutoff (a `LookAheadError` if a later row slipped through), and symbols with a `critical` data
quality issue that day are left out (single-symbol methods raise `DataError`). The checks live in
`atlas.data.quality`; `quality_report(lake, as_of, persist=True)` stores a day's issues in
`data_quality_issues`.

### What is left

1. **A block lasts as long as the issue is in the window.** A report covers the last
   `data.quality.window_sessions` (21) sessions whose bars are known. A critical issue (a stale,
   non-positive or inconsistent bar, or a split mismatch) blocks the symbol on every day whose
   window still contains it, about a month for one bad bar, unless the data is corrected: issues
   are recomputed from the lake each day, so a re-ingest lifts the block. Issues older than the
   window are not reported, so a long-ago bad bar still sits inside a 252-day feature window.
2. **Split mismatches are found from prices, not from the vendor's adjusted close.** The stored
   `adj_close` is the vendor's value at each bar's fetch time, so bars fetched on different days
   disagree after every later dividend; the check uses our own adjustment with the actions known
   at the cutoff. A recorded action whose session still shows an 8-sigma adjusted move does not
   match the prices; an 8-sigma move on a day without an action that is within 3% of a common
   split ratio (2, 3, 4, 5, 8, 10, 15, 20, 1.5, or their reverse) is an unrecorded split. An
   unrecorded split of another ratio, or one hidden by a large real move the same day, shows only
   as a `return_outlier` warning.
3. **Return outliers are warnings.** An 8-sigma move with no corporate action can be real
   (earnings, M&A), so it does not block by default (`severity.return_outlier`). A real move on
   an ex-dividend day is not reported at all.
4. **Fundamentals jumps are warnings,** compared quarter over quarter (10x either way, both values
   non-zero). Values that cross zero or start from zero are not compared, and only concepts a
   filing in the window reported are checked.
5. **Macro gaps use an inferred frequency.** The frequency comes from the median spacing of the
   known observation dates; a series with fewer than three observations is not checked, and the
   staleness limits include the usual publication lag (monthly: 100 days). Macro issues are
   warnings by default; made critical, they drop the series from `DataView.macro`.
6. **Vendor mixing is only flagged.** A symbol whose window holds bars from two vendors (Yahoo's
   consolidated volume and Alpaca's IEX-only volume) gets a `vendor_mix` warning; the volumes are
   not reconciled.
7. **Static and dated tables.** `instruments` has no knowledge time (today's names, sectors and
   exchanges, Stage 08), and index membership is dated by its start and end dates, so neither
   can be checked against the cutoff the way timestamped rows are.
8. **The cache sees writes through the same `Lake` object only.** A view's results are cached
   per cutoff, arguments and the lake's write generation; data written by another process after
   a view was created is seen only by a new view.
