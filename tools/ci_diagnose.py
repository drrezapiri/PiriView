"""Reproduce CI regressions using synthetic tests, recording every exit code."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

TARGETS = [
    'tests/test_lung_quick_ui.py::test_project_case_source_transitions_and_layout',
    'tests/test_lung_results_ui.py::test_results_responsive_and_scrollable_at_normal_and_150',
    'tests/test_statistics_palette.py::test_panel_expands_beyond_old_cap_and_restores_project_width',
    'tests/test_statistics_service.py::test_actual_chunked_calculation_cancels_and_releases_owner_leases',
    'tests/test_vasc15f2_ui.py::test_actual_palette_effect_apply_or_seed_click[seeded3d-volume]',
    'tests/test_vasc15f2_ui.py::test_actual_palette_effect_apply_or_seed_click[seeded3d-range]',
]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['isolated', 'combined', 'profile'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    groups = [[t] for t in TARGETS] if args.mode == 'isolated' else [TARGETS]
    if args.mode == 'profile':
        groups = [['tests/test_phase5_ui.py', 'tests/test_phase6_ui.py',
                   'tests/test_vascular_advanced_ui.py::test_visual_smoke_light_dark_and_narrow_sections']]
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent) + os.pathsep + str(Path('src').resolve()))
    rows = []
    for index, group in enumerate(groups):
        prefix = args.output / f'{args.mode}-{index}'
        env['CI_PROBE_LOG'] = str(prefix.with_suffix('.jsonl').resolve())
        command = [sys.executable, '-u', '-X', 'faulthandler', '-m', 'pytest', '-p', 'ci_probe',
                   '-o', 'addopts=', '-o', 'faulthandler_timeout=60', '-o', 'junit_family=xunit1', '-v', '--durations=20',
                   f'--junitxml={prefix.with_suffix(".xml")}', *group]
        start = time.perf_counter()
        result = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        prefix.with_suffix('.log').write_text(result.stdout, encoding='utf-8')
        print(result.stdout, flush=True)
        rows.append(dict(tests=group, exit_code=result.returncode, seconds=time.perf_counter()-start))
    (args.output / 'summary.json').write_text(json.dumps(rows, indent=2))
    print(json.dumps(rows, indent=2), flush=True)
    return int(any(row['exit_code'] for row in rows))

if __name__ == '__main__':
    raise SystemExit(main())
