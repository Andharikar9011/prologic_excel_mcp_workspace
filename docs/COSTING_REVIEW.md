# Workbook-owner review

The source workbook has five sheets and 267 formulas. LibreOffice recalculated an isolated sample copy outside the command sandbox. The output retained all 267 formula cells and had no cached formula errors. LibreOffice rewrote the external link index in `Calculation sheet!E39` from `[4]` to `[1]`. The referenced workbook was unavailable, so the cached value remains unverified. Both original workbooks retained their initial SHA-256 hashes.

The existing landmarks in `config/workbook_map.json` identify example cells and output locations. Before wiring approved costing stages, obtain a reviewed writable cell map with units, required fields and allowed values. Review selection A–J, specifications, material and motor rates, and any manually entered mechanical workout or power inputs. Confirm how those fields are grouped for approval.

Provide the referenced workbook or explicitly approve the value and unit of `Calculation sheet!E39` for the demo. Provide the approved demo specifications and purchase rates before the final costing run. The reported mass, motor power, mechanical total and final cost should reference confirmed output cells and the audited workbook export.

The calculation engine now rejects a recalculated copy when formula cells change beyond external link numbering or when cached Excel errors appear. Export requires a new destination file so an existing source workbook cannot be overwritten. The stage-specific approval workflow and audit export depend on the reviewed mapping.
