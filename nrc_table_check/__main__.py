import argparse
import csv
from decimal import Decimal, localcontext, ROUND_HALF_UP
import io
import json
from pathlib import Path
import re
import sys
from typing import TypedDict

COLUMNS = ('us_total', 'us_1unit', 'us_2to4', 'us_5plus', 'ne_total', 'ne_1unit', 'mw_total', 'mw_1unit', 's_total', 's_1unit', 'w_total', 'w_1unit')
REGIONS = ('ne_total', 'mw_total', 's_total', 'w_total')
TYPES = ('us_1unit', 'us_2to4', 'us_5plus')
MARKERS = ('(NA)', '(S)', 'S', 'X')
NUMBER = r'[+-]?[0-9]{1,12}(?:\.[0-9]{1,6})?'
MONTH = r'(?:000[1-9]|00[1-9][0-9]|0[1-9][0-9]{2}|[1-9][0-9]{3})-(?:0[1-9]|1[0-2])'
LABEL = r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}'
HEADERS = {'table': ('month', 'column', 'nsa', 'sa', 'factor'), 'change': ('column', 'current', 'base', 'published_pct', 'ci_halfwidth', 'star')}


class Finding(TypedDict):
    location: str
    rule: str
    severity: str
    message: str


Rows = list[list[str]]
Findings = list[Finding]
Values = dict[str, Decimal | None]


def ingest(path: str, command: str) -> Rows:
    data = sys.stdin.buffer.read() if path == '-' else Path(path).read_bytes()
    if not data or data.startswith(b'\xef\xbb\xbf') or b'\x00' in data:
        raise ValueError('empty input, BOM, or NUL byte')
    text = data.decode('utf-8', errors='strict')
    rows = list(csv.reader(io.StringIO(text, newline=''), strict=True))
    header = HEADERS[command]
    if not rows or tuple(rows[0]) != header:
        raise ValueError('invalid CSV header')
    if any(len(row) != len(header) for row in rows[1:]):
        raise ValueError('invalid CSV row length')
    return rows[1:]


def add(findings: Findings, location: str, rule: str, severity: str, message: str) -> None:
    findings.append({'location': location, 'rule': rule, 'severity': severity, 'message': message})


def clean(raw: str) -> str | None:
    return None if '\r' in raw or '\n' in raw else raw.strip(' \t')


def numeric(raw: str, field: str, label: str, loc: str, findings: Findings,
            minimum: Decimal | None = None, strict: bool = False) -> Decimal | None:
    value = clean(raw)
    if value is None:
        add(findings, loc, 'cells', 'error', f'{label}.{field} contains a line break')
    elif value == '':
        return None
    elif value in MARKERS:
        add(findings, loc, 'cells', 'info', f'{label}.{field} marker {value} treated as missing, not zero')
    elif not re.fullmatch(NUMBER, value):
        add(findings, loc, 'cells', 'error', f'{label}.{field} invalid numeric value {value}')
    else:
        number = Decimal(value)
        if minimum is not None and (number < minimum or (strict and number == minimum)):
            add(findings, loc, 'cells', 'error', f'{label}.{field} out of range: {value}')
        else:
            return number
    return None


def fixed(value: Decimal) -> str:
    return str(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def table(rows: Rows, series: str) -> Findings:
    findings: Findings = []
    entries: dict[tuple[str, str], tuple[int, Values | None]] = {}
    duplicates: set[tuple[str, str]] = set()
    for index, row in enumerate(rows, 1):
        month, col = clean(row[0]), clean(row[1])
        valid_month = month is not None and re.fullmatch(MONTH, month) is not None
        loc = month if valid_month else f'row:{index}'
        if not valid_month:
            add(findings, loc, 'cells', 'error', 'invalid month')
        valid_col = col is not None and col in COLUMNS
        if not valid_col:
            add(findings, loc, 'cells', 'error', 'invalid column')
        key = (month, col)
        if valid_month and valid_col:
            if key in entries:
                duplicates.add(key)
                add(findings, loc, 'cells', 'error', f'duplicate {month}, {col}; first row {entries[key][0]}')
            else:
                entries[key] = (index, None)
        label = col if valid_col else 'column'
        values = {name: numeric(raw, name, label, loc, findings, Decimal(0), name == 'factor') for name, raw in zip(('nsa', 'sa', 'factor'), row[2:])}
        if valid_month and valid_col and entries[key][0] == index:
            entries[key] = (index, values)
    months = sorted({key[0] for key in entries})
    for month in months:
        def get(col: str, field: str) -> Decimal | None:
            key = (month, col)
            return None if key not in entries or key in duplicates else entries[key][1][field]
        for field, kind, parts, tolerance in (('sa', 'region', REGIONS, Decimal('0')), ('sa', 'type', TYPES, Decimal('0')), ('nsa', 'region', REGIONS, Decimal('0.2')), ('nsa', 'type', TYPES, Decimal('0.1'))):
            if field == 'sa' and kind == 'type' and series != 'permits':
                continue
            total = get('us_total', field)
            values = [get(col, field) for col in parts]
            if total is None or any(value is None for value in values):
                continue
            summed = sum(values, Decimal(0))
            diff = abs(total - summed)
            if diff > tolerance:
                add(findings, month, 'additive', 'error', f"{field} {kind} sum mismatch: us_total={total}, sum({'+'.join(parts)})={summed} (diff={diff}, tolerance={tolerance})")
        for col in COLUMNS:
            if series == 'permits' and col in REGIONS:
                continue
            nsa, sa, factor = (get(col, field) for field in ('nsa', 'sa', 'factor'))
            if any(value is None for value in (nsa, sa, factor)):
                continue
            lhs = abs(sa * factor - Decimal(1200) * nsa)
            if lhs <= factor:
                continue
            severity = 'warning' if lhs <= Decimal('2.5') * factor else 'error'
            expected = Decimal(1200) * nsa / factor
            deviation = abs(sa - expected)
            threshold = '> 1.0, <= 2.5' if severity == 'warning' else '> 2.5'
            add(findings, month, 'factor', severity, f'{col} sa={sa} differs from 12*nsa/(factor/100)={fixed(expected)} by {fixed(deviation)} ({threshold})')
    return findings


def change(rows: Rows) -> Findings:
    findings: Findings = []
    for index, row in enumerate(rows, 1):
        loc = f'row:{index}'
        col = clean(row[0])
        valid_col = col is not None and re.fullmatch(LABEL, col) is not None
        if not valid_col:
            add(findings, loc, 'cells', 'error', 'invalid column')
        label = col if valid_col else 'column'
        values: Values = {}
        for name, raw in zip(('current', 'base', 'published_pct', 'ci_halfwidth'), row[1:5]):
            values[name] = numeric(raw, name, label, loc, findings, None if name == 'published_pct' else Decimal(0), name == 'base')
        star = clean(row[5])
        valid_star = star in ('', '*')
        if not valid_star:
            add(findings, loc, 'cells', 'error', f'{label}.star invalid value')
        current, base, pct, halfwidth = (values[name] for name in ('current', 'base', 'published_pct', 'ci_halfwidth'))
        if not valid_col or any(value is None for value in (current, base, pct)):
            continue
        if abs(pct * base - Decimal(100) * (current - base)) > Decimal('0.1') * base:
            expected = Decimal(100) * (current - base) / base
            add(findings, loc, 'change', 'error', f'{col} published_pct={pct} differs from recomputed {fixed(expected)} by {fixed(abs(pct - expected))} (> 0.1)')
        if halfwidth is None or not valid_star:
            continue
        absolute = abs(pct).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
        width = halfwidth.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
        if absolute == width:
            add(findings, loc, 'change', 'warning', f'{col} star edge: abs(published_pct)={absolute} equals ci_halfwidth={width} at 1 decimal (star={star})')
        elif absolute < width and star == '':
            add(findings, loc, 'change', 'error', f"{col} missing '*' (abs(published_pct)={absolute} < ci_halfwidth={width})")
        elif absolute > width and star == '*':
            add(findings, loc, 'change', 'error', f"{col} unexpected '*' (abs(published_pct)={absolute} > ci_halfwidth={width})")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description='Check consistency of NRC tables offline.')
    sub = parser.add_subparsers(dest='command', required=True)
    t = sub.add_parser('table')
    t.add_argument('path')
    t.add_argument('--series', required=True, choices=('permits', 'starts', 'completions'))
    t.add_argument('--json', action='store_true')
    c = sub.add_parser('change')
    c.add_argument('path')
    c.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        rows = ingest(args.path, args.command)
    except (OSError, UnicodeError, ValueError, csv.Error) as error:
        print(f'input error: {error}', file=sys.stderr)
        return 2
    with localcontext() as ctx:
        ctx.prec = 50
        findings = table(rows, args.series) if args.command == 'table' else change(rows)
    counts = {name: sum(item['severity'] == name for item in findings) for name in ('error', 'warning', 'info')}
    if args.json:
        output = {'command': args.command}
        if args.command == 'table':
            output['series'] = args.series
        output.update(ok=counts['error'] == 0, summary={'errors': counts['error'], 'warnings': counts['warning'], 'info': counts['info'], 'rows_read': len(rows)}, findings=findings)
        print(json.dumps(output))
    else:
        for item in findings:
            print(f"{item['location']} {item['rule']} {item['severity']}: {item['message']}")
    return int(counts['error'] > 0)


if __name__ == '__main__':
    sys.exit(main())
