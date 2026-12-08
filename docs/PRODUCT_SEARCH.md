# Catalog search

Search defaults to every indexed source. Exact model or product-name matches come first, followed by records containing all search tokens in the FTS5 fields and then fuzzy suggestions. Use the match type and explanation to review candidates. Fuzzy scores measure string similarity. The fallback evaluates at most 1,500 filtered candidates.

Filters include source ID, sheet, manufacturer, category, currency and inclusive decimal price bounds. Prices are returned as decimal strings or null, with the original price text. Currency comes directly from the catalog. Filter by currency when comparing amounts across sources.

Pages contain up to 50 records and accept offsets through 1,000. Each record cites the source filename, worksheet, Excel row and indexing time. A manual refresh replaces that source's record IDs. Retrieve a fresh candidate before using a price from a refreshed source.

An ad hoc local benchmark indexed 100,000 generated records in 12.4 seconds. Single queries took approximately 115 ms for an exact model search, 7 ms for a full-text search and 117 ms for a typo search. One query per case was measured. The million-record target remains unverified.
