# Reference data

## shares_outstanding.csv

The denominator for the whole tracker. Ships **empty** on purpose: this repo
does not bundle unverified numbers.

| column | required | meaning |
|---|---|---|
| `isin` | yes | ISIN of the **voting** equity class |
| `symbol` | no | NSE symbol, for display |
| `name` | no | canonical company name (overrides AMC spellings) |
| `shares_outstanding` | yes | voting shares only — exclude DVR / non-voting classes |
| `promoter_pct` | no | enables the free-float column |
| `price` | no | enables headroom in ₹ crore |
| `as_of` | no | date of the figure |
| `source` | no | where you got it (filing URL preferred) |
| `notes` | no | anything odd about the share structure |

Any ISIN missing here shows as `UNKNOWN` in the UI rather than being
dropped, so gaps stay visible.

### Where to get it

1. **Best:** quarterly shareholding pattern filings on NSE/BSE. Authoritative,
   gives promoter % in the same document.
2. **Quick:** `shares_outstanding = market_cap / price`. Convenient and wrong
   whenever a company has multiple share classes.
3. **Partial:** NSE index factsheets publish free-float factors, but only for
   index constituents.

Expanding coverage of this file is the highest-leverage contribution here.
Please cite a filing URL in `source` for anything you add.
