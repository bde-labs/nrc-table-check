import json
from pathlib import Path
import subprocess
import sys
import unittest

T = 'month,column,nsa,sa,factor\n'
C = 'column,current,base,published_pct,ci_halfwidth,star\n'


class CLITests(unittest.TestCase):
    def run_cli(self, *args, data=None):
        return subprocess.run([sys.executable, '-B', '-m', 'nrc_table_check', *args], input=data, capture_output=True)

    def table(self, rows, series='starts', json_mode=False):
        args = ['table', '-', '--series', series]
        if json_mode:
            args.append('--json')
        return self.run_cli(*args, data=(T + rows).encode())

    def change(self, rows, json_mode=False):
        args = ['change', '-']
        if json_mode:
            args.append('--json')
        return self.run_cli(*args, data=(C + rows).encode())

    def malformed(self, result):
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b'')
        self.assertTrue(result.stderr)

    def test_cli_missing_subcommand_exits_2(self):
        self.malformed(self.run_cli())

    def test_cli_table_missing_path_exits_2(self):
        self.malformed(self.run_cli('table', '--series', 'starts'))

    def test_cli_table_missing_series_exits_2(self):
        self.malformed(self.run_cli('table', 'samples/starts-valid.csv'))

    def test_cli_table_invalid_series_exits_2(self):
        self.malformed(self.run_cli('table', 'samples/starts-valid.csv', '--series', 'sales'))

    def test_cli_change_missing_path_exits_2(self):
        self.malformed(self.run_cli('change'))

    def test_cli_unknown_flag_exits_2(self):
        self.malformed(self.run_cli('table', '-', '--series', 'starts', '--bogus'))
        self.malformed(self.run_cli('change', '-', '--bogus'))

    def test_unreadable_missing_file_exits_2(self):
        self.malformed(self.run_cli('change', 'missing.csv'))
        self.malformed(self.run_cli('change', '.'))

    def test_unreadable_invalid_utf8_bom_and_nul_exit_2(self):
        for data in (b'\xff\xfe\n', b'\xef\xbb\xbf' + T.encode(), T.encode() + b'\x00'):
            self.malformed(self.run_cli('table', '-', '--series', 'starts', data=data))

    def test_unreadable_empty_wrong_header_and_ragged_row_exit_2(self):
        for data in (b'', b'wrong\n', T.encode() + b'a,b\n', T.encode() + b'\n', T.encode() + b'"bad\n'):
            self.malformed(self.run_cli('table', '-', '--series', 'starts', data=data))

    def test_header_only_csv_passes_exit_0(self):
        for result in (self.table('', json_mode=True), self.change('', json_mode=True)):
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)['summary']['rows_read'], 0)

    def test_cells_markers_named_and_treated_as_missing(self):
        for marker in ('(NA)', '(S)', 'S', 'X'):
            for result in (self.table(f'2026-01,us_total,{marker},999,1\n'), self.change(f'a,{marker},100,20,30,\n')):
                self.assertEqual(result.returncode, 0)
                self.assertIn(f'marker {marker} treated as missing, not zero'.encode(), result.stdout)
                self.assertNotIn(b'change error', result.stdout)
                self.assertNotIn(b'factor ', result.stdout)

    def test_cells_blank_and_sparse_months_silent_pass(self):
        result = self.table('2026-01,us_total,,,\n2026-02,ne_total,1,,\n')
        self.assertEqual((result.returncode, result.stdout), (0, b''))

    def test_cells_invalid_text_abc_and_non_allowlist_numbers_error(self):
        for value in ('abc', 'NaN', '"1,200"', '1e3', '١', '.5', '5.', '1000000000000'):
            result = self.table(f'2026-01,us_total,{value},,\n')
            self.assertEqual(result.returncode, 1)
            self.assertIn(b'cells error', result.stdout)

    def test_cells_invalid_month_unknown_column_and_range_errors(self):
        cases = (
            (self.table, '2026-13,us_total,,,', b'invalid month'),
            (self.table, '2026-01,us_other,,,', b'invalid column'),
            (self.table, '2026-01,us_total,-1,,', b'us_total.nsa out of range'),
            (self.table, '2026-01,us_total,,-1,', b'us_total.sa out of range'),
            (self.table, '2026-01,us_total,,,0', b'us_total.factor out of range'),
            (self.change, 'bad label,1,1,0,0,', b'invalid column'),
            (self.change, 'a,-1,1,0,0,', b'a.current out of range'),
            (self.change, 'a,1,0,0,0,', b'a.base out of range'),
            (self.change, 'a,1,1,0,-1,', b'a.ci_halfwidth out of range'),
            (self.change, 'a,1,1,0,0,**', b'a.star invalid value'),
        )
        for run, row, message in cases:
            with self.subTest(row=row):
                result = run(row + '\n')
                self.assertEqual(result.returncode, 1)
                self.assertIn(b'cells error: ' + message, result.stdout)
        result = self.table('2026-01,us_total,"1\n2",,\n')
        self.assertEqual(result.returncode, 1)

    def test_cells_duplicate_month_column_error_and_poisoned(self):
        result = self.table('2026-01,us_total,90,1130,96\n2026-01,us_total,90,1130,96\n2026-01,ne_total,,1,\n2026-01,mw_total,,1,\n2026-01,s_total,,1,\n2026-01,w_total,,1,\n')
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'first row 1', result.stdout)
        self.assertNotIn(b'factor ', result.stdout)
        self.assertNotIn(b'additive ', result.stdout)

    def test_additive_sa_region_pass_and_fail(self):
        parts = ''.join(f'2026-01,{c},,{v},\n' for c, v in zip(('ne_total','mw_total','s_total','w_total'), (120,200,600,280)))
        self.assertEqual(self.table('2026-01,us_total,,1200,\n' + parts).returncode, 0)
        result = self.table('2026-01,us_total,,1201,\n' + parts)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'sa region sum mismatch', result.stdout)

    def test_additive_sa_type_permits_vs_starts_completions(self):
        for series in ('permits', 'starts', 'completions'):
            for middle in ('100', '(S)'):
                rows = f'2026-01,us_total,,1000,\n2026-01,us_1unit,,600,\n2026-01,us_2to4,,{middle},\n2026-01,us_5plus,,200,\n'
                result = self.table(rows, series)
                self.assertEqual(result.returncode, int(series == 'permits' and middle == '100'))
        self.assertEqual(self.table('2026-01,us_total,,900,\n2026-01,us_1unit,,600,\n2026-01,us_2to4,,100,\n2026-01,us_5plus,,200,\n', 'permits').returncode, 0)

    def test_additive_nsa_region_and_type_tolerances(self):
        for parts in (('ne_total','mw_total','s_total','w_total'), ('us_1unit','us_2to4','us_5plus')):
            for total, expected in (('10.1', 0), ('10.2', 0 if len(parts) == 4 else 1), ('10.3', 1)):
                rows = f'2026-01,us_total,{total},,\n' + ''.join(f'2026-01,{part},{"10" if i == 0 else "0"},,\n' for i, part in enumerate(parts))
                self.assertEqual(self.table(rows).returncode, expected)

    def test_additive_skips_when_any_part_is_marker(self):
        for parts in (('ne_total', 'mw_total', 's_total', 'w_total'),
                      ('us_1unit', 'us_2to4', 'us_5plus')):
            for marker in ('(S)', 'X'):
                rows = '2026-01,us_total,100,1200,\n'
                rows += ''.join(
                    f'2026-01,{part},{marker if i == 0 else "1"},{marker if i == 0 else "1"},\n'
                    for i, part in enumerate(parts)
                )
                result = self.table(rows, 'permits')
                self.assertEqual(result.returncode, 0)
                self.assertIn(f'marker {marker}'.encode(), result.stdout)
                self.assertNotIn(b'additive ', result.stdout)

    def test_factor_pass_warning_and_error_thresholds(self):
        for sa, status, finding in (('1125', 0, b''), ('1126', 0, b''), ('1127', 0, b'factor warning'), ('1127.5', 0, b'factor warning'), ('1130', 1, b'factor error')):
            result = self.table(f'2026-01,us_total,90.0,{sa},96.0\n')
            self.assertEqual(result.returncode, status)
            if finding:
                self.assertIn(finding, result.stdout)
            else:
                self.assertEqual(result.stdout, b'')

    def test_factor_exact_cross_multiplication_repeating_decimal(self):
        # 1200 / 97.3 repeats. Test the closest allowed values on both sides
        # of the 1.0 and 2.5 deviation boundaries.
        for sa, status, finding in (('13.332990', 0, b''),
                                    ('13.332991', 0, b'factor warning'),
                                    ('14.832990', 0, b'factor warning'),
                                    ('14.832991', 1, b'factor error')):
            result = self.table(f'2026-01,us_total,1,{sa},97.3\n')
            self.assertEqual(result.returncode, status)
            if finding:
                self.assertIn(finding, result.stdout)
            else:
                self.assertEqual(result.stdout, b'')

    def test_factor_permits_skips_four_regional_totals_only(self):
        for col in ('ne_total','mw_total','s_total','w_total','us_total','ne_1unit'):
            row = f'2026-01,{col},90,1130,96\n'
            self.assertEqual(self.table(row, 'permits').returncode, int(col not in ('ne_total','mw_total','s_total','w_total')))
            for series in ('starts', 'completions'):
                self.assertEqual(self.table(row, series).returncode, 1)

    def test_change_percent_recompute_pass_boundary_and_fail(self):
        for row, status in (('a,1300,1200,8.3,,', 0), ('a,1100,1000,10.1,,', 0), ('a,1300,1200,8.9,,', 1)):
            self.assertEqual(self.change(row + '\n').returncode, status)

    def test_change_star_required_and_forbidden(self):
        for width, star, status in (('9.0','*',0), ('9.0','',1), ('5.0','',0), ('5.0','*',1)):
            self.assertEqual(self.change(f'a,1300,1200,8.3,{width},{star}\n').returncode, status)

    def test_change_star_edge_warning_at_one_decimal(self):
        for current, pct in (('1300','8.3'), ('1100','-8.3')):
            for star in ('', '*'):
                result = self.change(f'a,{current},1200,{pct},8.3,{star}\n')
                self.assertEqual(result.returncode, 0)
                self.assertIn(b'warning', result.stdout)
                self.assertIn(b'edge', result.stdout)

    def test_change_marker_skip_rules(self):
        for row in ('a,X,1200,8.9,9,', 'a,1300,(S),8.9,9,', 'a,1300,1200,X,9,'):
            result = self.change(row + '\n')
            self.assertEqual(result.returncode, 0)
            self.assertNotIn(b'change error', result.stdout)
        result = self.change('a,1300,1200,8.9,X,\n')
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'change error', result.stdout)

    def test_json_output_contract_table_and_change(self):
        for result, keys in ((self.table('2026-01,us_total,90,1130,96\n', json_mode=True), {'command','series','ok','summary','findings'}), (self.change('a,1300,1200,8.9,9,\n', json_mode=True), {'command','ok','summary','findings'})):
            obj = json.loads(result.stdout)
            self.assertEqual(set(obj), keys)
            self.assertEqual(set(obj['summary']), {'errors','warnings','info','rows_read'})
            self.assertFalse(obj['ok'])
            self.assertEqual(set(obj['findings'][0]), {'location','rule','severity','message'})
        obj = json.loads(self.table('2026-02,us_total,90,1130,96\n2026-01,us_total,90,1130,96\n', json_mode=True).stdout)
        self.assertEqual([f['location'] for f in obj['findings']], ['2026-01', '2026-02'])
        obj = json.loads(self.change('bad label,-1,0,abc,-1,**\na,1300,1200,8.9,9,\nb,1300,1200,8.9,X,\n', json_mode=True).stdout)
        self.assertEqual(
            [(f['location'], f['rule'], f['severity'], f['message']) for f in obj['findings']],
            [
                ('row:1', 'cells', 'error', 'invalid column'),
                ('row:1', 'cells', 'error', 'column.current out of range: -1'),
                ('row:1', 'cells', 'error', 'column.base out of range: 0'),
                ('row:1', 'cells', 'error', 'column.published_pct invalid numeric value abc'),
                ('row:1', 'cells', 'error', 'column.ci_halfwidth out of range: -1'),
                ('row:1', 'cells', 'error', 'column.star invalid value'),
                ('row:2', 'change', 'error', 'a published_pct=8.9 differs from recomputed 8.33 by 0.57 (> 0.1)'),
                ('row:2', 'change', 'error', "a missing '*' (abs(published_pct)=8.9 < ci_halfwidth=9.0)"),
                ('row:3', 'cells', 'info', 'b.ci_halfwidth marker X treated as missing, not zero'),
                ('row:3', 'change', 'error', 'b published_pct=8.9 differs from recomputed 8.33 by 0.57 (> 0.1)'),
            ],
        )

    def test_committed_samples_and_no_temp_artifacts(self):
        cases = (('starts-valid.csv','table','starts',0), ('permits-valid.csv','table','permits',0), ('table-warnings.csv','table','starts',0), ('table-errors.csv','table','starts',1), ('changes-valid.csv','change',None,0), ('changes-errors.csv','change',None,1))
        self.assertEqual({p.name for p in Path('samples').iterdir()}, {case[0] for case in cases})
        for name, command, series, status in cases:
            args = [command, 'samples/' + name]
            if series:
                args += ['--series', series]
            self.assertEqual(self.run_cli(*args).returncode, status, name)
        self.assertFalse(list(Path('.').rglob('__pycache__')))


if __name__ == '__main__':
    unittest.main()
