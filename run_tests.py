#!/usr/bin/env python3
"""Repository-only unittest runner with comparable, non-secret skip summaries."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys
import unittest


class SummaryResult(unittest.TextTestResult):
    """Count successful test cases without inferring them from subtest counts."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


def installed_version(distribution):
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def environment():
    # Do not report usernames, UIDs, interpreter/provider paths, argv, or
    # environment values (including the opt-in executable's actual pathname).
    owner = "not_posix"
    if os.name == "posix":
        owner = "privileged_root" if os.getuid() == 0 else "ordinary_owner"
    return {
        "python": platform.python_version(),
        "platform": sys.platform,
        "owner_class": owner,
        "mcp_version": installed_version("mcp"),
        "httpx_version": installed_version("httpx"),
        "python_miio_version": installed_version("python-miio"),
        "provider_smoke_opt_in": bool(os.environ.get("MHOME_SMOKE_PROVIDER")),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tests", nargs="*", help="unittest dotted module/class/test selectors; default: discovery")
    args = parser.parse_args(argv)
    loader = unittest.TestLoader()
    root = Path(__file__).resolve().parent
    suite = (loader.loadTestsFromNames(args.tests) if args.tests else
             loader.discover(str(root), top_level_dir=str(root)))
    result = unittest.TextTestRunner(verbosity=2, resultclass=SummaryResult).run(suite)
    successful = result.testsRun > 0 and result.wasSuccessful()
    report = {
        "schema_version": 1,
        "environment": environment(),
        "tests_run": result.testsRun,
        "passed": result.passed,
        "failure_count": len(result.failures),
        "error_count": len(result.errors),
        "expected_failure_count": len(result.expectedFailures),
        "unexpected_success_count": len(result.unexpectedSuccesses),
        "skip_count": len(result.skipped),
        "skipped": [{"test": test.id(), "reason": reason} for test, reason in result.skipped],
        "successful": successful,
    }
    # Keep the ordinary verbose unittest output too. Copy this one line for
    # cross-host comparison; a successful run with skips is not full coverage.
    print("MHOME_TEST_SUMMARY " + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
    return 0 if successful else 1


if __name__ == "__main__":
    sys.exit(main())
