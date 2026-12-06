# nrc-table-check

Offline consistency checker for U.S. Census New Residential Construction (NRC) permits, starts, and completions CSV tables.

[![Checks](https://github.com/bde-labs/nrc-table-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/nrc-table-check/actions/workflows/checks.yml) ![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.11+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/nrc-table-check nrc-table-check table path/to/starts.csv --series starts

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/nrc-table-check
nrc-table-check change path/to/changes.csv --json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/nrc-table-check.git && cd nrc-table-check
python3 -B -m nrc_table_check table samples/starts-valid.csv --series starts
```

The bundled synthetic starts sample exits 0:

```
2026-01 cells info: us_2to4.sa marker (S) treated as missing, not zero
```

## Overview

This offline tool checks internal consistency of CSV tables of New Residential Construction data. It uses Python 3.11 or later and the standard library. The samples are entirely synthetic.

```sh
python3 -B -m nrc_table_check table samples/starts-valid.csv --series starts
python3 -B -m nrc_table_check table samples/permits-valid.csv --series permits --json
python3 -B -m nrc_table_check change samples/changes-valid.csv
python3 -B -m nrc_table_check change - --json < samples/changes-valid.csv
bash check
```

Use `-` as the path to read standard input. The `table` series is `permits`, `starts`, or `completions`. The `--json` flag produces a summary and findings. Exit 0 means valid input without errors, including warnings and informational findings. Exit 1 means a consistency or cell error. Exit 2 means a usage or input format error.

SA additivity has exact tolerance 0, measured on 2024 onward; older historical series had small non-zero differences. NSA tolerances are 0.1 for type and 0.2 for region, reflecting one-decimal rounding. Factor deviations of at most 1.0 pass, over 1.0 through 2.5 warn, and over 2.5 error; these tolerances were measured on starts and completions. For permits, factor checks skip the four regional totals `ne_total`, `mw_total`, `s_total`, and `w_total`: the identity fails for most cells in real workbooks, with measured maximum deviation 23.1. The files do not state a reason. Percent changes have a 0.1 percentage point tolerance, reflecting Census computing changes from unrounded levels.

Preliminary NRC releases arrive on the 12th federal workday or later, while revised permits arrive about a week later. A release PDF and workbook can legitimately disagree on permits during that window. Tolerances were measured on October 2026 files and may need revision after the January 2027 Survey of Construction sample redesign. Tables without the discontinued "permit-issuing places" supplement are valid.

These checks cover internal table consistency only. They make no claim about whether Census figures are right, what they mean for the housing market, or any forecast or advice.

## Contributing

Bug reports, edge cases, and pull requests are welcome via [GitHub Issues](https://github.com/bde-labs/nrc-table-check/issues) and [Discussions](https://github.com/bde-labs/nrc-table-check/discussions). Run `bash check` before submitting changes.
