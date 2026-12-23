#!/usr/bin/env python3
"""Run all tests in this folder with coverage and produce a report.

Usage:
    python3 test/run_tests.py

Writes a Markdown report to test/reports/report.md and an HTML coverage
report to test/reports/coverage/. Exits non-zero if any test fails.
"""
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = Path(__file__).resolve().parent
REPORTS_DIR = TEST_DIR / "reports"
COVERAGE_XML = REPORTS_DIR / "coverage.xml"

PYTEST = [sys.executable, "-m", "pytest", "test/",
          "--cov=src", "--cov-report=term-missing", "--cov-report=xml",
          "--cov-report=html", "-v"]


def main():
    REPORTS_DIR.mkdir(exist_ok=True)
    for stale in REPORTS_DIR.glob("*"):
        if stale.is_dir():
            shutil.rmtree(stale)
        else:
            stale.unlink()

    print(f"Running: {' '.join(PYTEST)}")
    proc = subprocess.run(PYTEST, cwd=PROJECT_ROOT, capture_output=True, text=True)
    output = proc.stdout + proc.stderr
    print(output)

    coverage_path = PROJECT_ROOT / "coverage.xml"
    html_path = PROJECT_ROOT / "htmlcov"

    report = []
    report.append("# Photo Tools — Test Report")
    report.append("")
    report.append(f"- Timestamp: {__import__('datetime').datetime.now():%Y-%m-%d %H:%M:%S}")
    report.append(f"- Exit code: {proc.returncode}")
    status = "PASSED" if proc.returncode == 0 else "FAILED"
    report.append(f"- Result: **{status}**")
    report.append("")

    passed = output.count(" PASSED")
    failed = output.count(" FAILED")
    report.append(f"- Tests passed: {passed}")
    report.append(f"- Tests failed: {failed}")
    report.append("")

    # coverage summary line
    cov_line = next((l for l in output.splitlines() if l.startswith("TOTAL")), None)
    if cov_line:
        report.append("## Coverage")
        report.append("")
        for line in output.splitlines():
            if "%" in line and "src/" in line:
                report.append(f"- `{line.strip()}`")
        report.append("")
        report.append(f"**Total:** {cov_line.strip()}")
        report.append("")
        report.append("HTML report: `test/reports/coverage/index.html` (if `htmlcov/` was produced)")
    else:
        report.append("## Coverage\n\nNo coverage data collected (pytest-cov missing?).\n")

    # raw pytest output
    report.append("## Raw output\n\n```")
    report.append(output)
    report.append("```")

    # move artifacts into test/reports/
    if coverage_path.exists():
        shutil.move(str(coverage_path), str(REPORTS_DIR / "coverage.xml"))
    if html_path.exists():
        shutil.move(str(html_path), str(REPORTS_DIR / "coverage"))

    report_file = REPORTS_DIR / "report.md"
    report_file.write_text("\n".join(report))

    print(f"\nReport written to: {report_file}")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
