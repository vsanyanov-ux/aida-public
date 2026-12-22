#!/usr/bin/env python3
"""
Pre-Release Regression Evals & Quality Gate Runner
==================================================
Runs canonical Google `agents-cli eval` datasets and trajectory evaluations.
Used by `deploy/create_release.ps1` and CI/CD pipelines to block releases on regressions.

Usage:
  python evals/run_regression_evals.py --mock --threshold 95
  python evals/run_regression_evals.py --live --business forma
"""

import os
import sys
import json
import time
import shutil
import tempfile
import atexit
import argparse
from pathlib import Path
from typing import Dict, Any, List

if not os.environ.get("AI_ADMIN_TEST_DB_DIR"):
    _EVAL_SANDBOX_DIR = tempfile.mkdtemp(prefix="ai_admin_eval_dbs_")
    os.environ["AI_ADMIN_TEST_DB_DIR"] = _EVAL_SANDBOX_DIR
    atexit.register(lambda: shutil.rmtree(_EVAL_SANDBOX_DIR, ignore_errors=True))

# Ensure UTF-8 output on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"Предупреждение кодировки консоли: {e}\n")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trajectory_evaluator import TrajectoryEvaluator

# Colors for terminal output
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


def generate_html_report(summary: Dict[str, Any], output_path: Path):
    """Generates an interactive and visually styled HTML report for evaluation results."""
    passed_pct = summary["overall_pass_rate"] * 100
    badge_color = "#22c55e" if summary["quality_gate_passed"] else "#ef4444"
    status_text = "PASSED (Quality Gate OK)" if summary["quality_gate_passed"] else "FAILED (Regression Detected)"

    cases_html = []
    for r in summary["results"]:
        case_badge = '<span style="color:#22c55e;font-weight:bold;">PASS</span>' if r["passed"] else '<span style="color:#ef4444;font-weight:bold;">FAIL</span>'
        
        metrics_rows = []
        for m in r["metric_verdicts"]:
            m_status = "✅" if m["passed"] else "❌"
            metrics_rows.append(f"""
                <tr>
                    <td style="padding:6px;border-bottom:1px solid #334155;">{m_status} <strong>{m['name']}</strong></td>
                    <td style="padding:6px;border-bottom:1px solid #334155;">{m['score']:.2f}</td>
                    <td style="padding:6px;border-bottom:1px solid #334155;color:#94a3b8;">{m['reasoning']}</td>
                </tr>
            """)

        traj_rows = []
        for t in r.get("trajectory_log", []):
            traj_rows.append(f"""
                <div style="margin-bottom:8px;padding:8px;background:#0f172a;border-radius:4px;border-left:3px solid #38bdf8;">
                    <div style="color:#38bdf8;font-weight:600;font-size:0.85em;">Turn {t.get('turn_index', 0)}</div>
                    <div><strong>User:</strong> {t.get('user_input', '')}</div>
                    <div style="margin-top:4px;color:#cbd5e1;"><strong>Agent:</strong> {t.get('agent_output', '')}</div>
                </div>
            """)

        cases_html.append(f"""
        <div style="margin-bottom:20px;padding:16px;background:#1e293b;border-radius:8px;border:1px solid #334155;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <h3 style="margin:0;color:#f8fafc;font-size:1.1em;">[{r['business_type'].upper()}] {r['title']} ({r['eval_case_id']})</h3>
                <div style="font-size:1.1em;">{case_badge} &nbsp; Score: <strong>{r['overall_score']:.2f}</strong></div>
            </div>
            
            <table style="width:100%;border-collapse:collapse;margin-top:10px;font-size:0.9em;color:#f1f5f9;">
                <thead>
                    <tr style="background:#0f172a;text-align:left;">
                        <th style="padding:6px;">Metric</th>
                        <th style="padding:6px;width:80px;">Score</th>
                        <th style="padding:6px;">Verdict Reason</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(metrics_rows)}
                </tbody>
            </table>

            <details style="margin-top:12px;color:#94a3b8;font-size:0.9em;">
                <summary style="cursor:pointer;color:#38bdf8;">🔍 View Conversation Trajectory ({r['turns_executed']} turns)</summary>
                <div style="margin-top:10px;">
                    {''.join(traj_rows)}
                </div>
            </details>
        </div>
        """)

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Regression Eval Results - {summary['dataset_name']}</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 24px; }}
        .container {{ max-width: 1000px; margin: 0 auto; }}
        .header {{ background: #1e293b; padding: 24px; border-radius: 10px; margin-bottom: 24px; border: 1px solid #334155; }}
        .badge {{ display: inline-block; padding: 6px 14px; border-radius: 20px; font-weight: 700; background: {badge_color}; color: #ffffff; font-size: 0.95em; }}
        .stat-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-top: 16px; }}
        .stat-card {{ background: #0f172a; padding: 12px; border-radius: 6px; text-align: center; border: 1px solid #334155; }}
        .stat-val {{ font-size: 1.5em; font-weight: bold; color: #38bdf8; }}
        .stat-lbl {{ font-size: 0.8em; color: #94a3b8; text-transform: uppercase; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div style="display:flex;justify-content:space-between;align-items:center;">
                <div>
                    <h1 style="margin:0 0 6px 0;font-size:1.6em;">🧪 CRM AI Administrator - Regression Quality Gate</h1>
                    <div style="color:#94a3b8;font-size:0.9em;">Dataset: <strong>{summary['dataset_name']}</strong> | Mode: <strong>{summary['mode']}</strong> | Time: {summary['timestamp']}</div>
                </div>
                <div><span class="badge">{status_text}</span></div>
            </div>
            
            <div class="stat-grid">
                <div class="stat-card"><div class="stat-val">{summary['total_cases']}</div><div class="stat-lbl">Total Cases</div></div>
                <div class="stat-card"><div class="stat-val" style="color:#22c55e;">{summary['passed_cases']}</div><div class="stat-lbl">Passed</div></div>
                <div class="stat-card"><div class="stat-val" style="color:#ef4444;">{summary['failed_cases']}</div><div class="stat-lbl">Failed</div></div>
                <div class="stat-card"><div class="stat-val">{passed_pct:.1f}%</div><div class="stat-lbl">Pass Rate</div></div>
            </div>
        </div>

        <div>
            {''.join(cases_html)}
        </div>
    </div>
</body>
</html>
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html_content)


def main():
    parser = argparse.ArgumentParser(description="Run pre-release regression evals and quality gate.")
    parser.add_argument("--mock", action="store_true", default=True, help="Deterministic fast mock mode (default)")
    parser.add_argument("--live", action="store_true", help="Live LLM inference mode")
    parser.add_argument("--dataset", type=str, default="tests/eval/datasets/golden_multi_turn_trajectories.json")
    parser.add_argument("--threshold", type=float, default=0.95, help="Quality gate pass rate threshold (e.g. 0.95 or 95)")
    parser.add_argument("--output-dir", type=str, default="artifacts/grade_results")
    parser.add_argument("--verbose", action="store_true", help="Verbose console output")

    args = parser.parse_args()

    mode = "live" if args.live else "mock"
    threshold = (args.threshold / 100.0) if args.threshold > 1.0 else args.threshold

    print("=" * 80)
    print(f"{BOLD}{CYAN}🧪 AGENTS-CLI TRAJECTORY EVALUATION & PRE-RELEASE QUALITY GATE{RESET}")
    print(f"Dataset:   {args.dataset}")
    print(f"Mode:      {mode.upper()} ({'Live LLM API' if mode == 'live' else 'Deterministic Replay'})")
    print(f"Threshold: {threshold * 100:.1f}%")
    print("=" * 80)

    evaluator = TrajectoryEvaluator(mode=mode, threshold=threshold)
    
    try:
        summary = evaluator.evaluate_dataset(args.dataset)
    except Exception as e:
        print(f"{RED}❌ Error running evaluation dataset: {e}{RESET}")
        sys.exit(1)

    # Print summary table in console
    print("\n" + f"{BOLD}RESULTS SUMMARY:{RESET}")
    print("-" * 80)
    for r in summary["results"]:
        status_icon = f"{GREEN}✅ PASS{RESET}" if r["passed"] else f"{RED}❌ FAIL{RESET}"
        print(f"{status_icon} [{r['business_type'].upper()}] {r['eval_case_id']}: {r['title']} (Score: {r['overall_score']:.2f})")
        if not r["passed"] and r["failure_reasons"]:
            for reason in r["failure_reasons"]:
                print(f"      {YELLOW}↳ {reason}{RESET}")

    print("-" * 80)
    pass_pct = summary["overall_pass_rate"] * 100
    print(f"Total: {summary['total_cases']} | Passed: {summary['passed_cases']} | Failed: {summary['failed_cases']} | Pass Rate: {pass_pct:.1f}%")
    print(f"Execution time: {summary['elapsed_seconds']}s")

    # Save artifacts
    timestamp_str = time.strftime("%Y%m%d_%H%M%S")
    out_dir = PROJECT_ROOT / args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / f"results_{timestamp_str}.json"
    html_path = out_dir / f"results_{timestamp_str}.html"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    generate_html_report(summary, html_path)
    print(f"\n{CYAN}📄 Artifacts generated:{RESET}")
    print(f"   JSON: {json_path}")
    print(f"   HTML: {html_path}")

    # Check Quality Gate
    if summary["quality_gate_passed"]:
        print(f"\n{GREEN}{BOLD}🎉 QUALITY GATE PASSED! Release can proceed safely.{RESET}\n")
        sys.exit(0)
    else:
        print(f"\n{RED}{BOLD}🚨 QUALITY GATE FAILED! Regression detected. Aborting release.{RESET}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
