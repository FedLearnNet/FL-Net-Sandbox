#!/usr/bin/env python3
"""Tests a query and federated learning on the running sandbox, see "Automated learning test" in the README.

    python3 test_learning.py                   runs all cases
    python3 test_learning.py --case platform   only with the Platform as aggregator

Queries the clients, creates a project and trains, checks and publishes a public model per case.
Everything it creates stays in the sandbox, so it can be looked at in the Platform UI.
"""
import argparse
import sys
import time

from learning_test import steps
from learning_test.api import TestFailure
from learning_test.steps import Case

CASES = [
    Case("platform", platform_aggregates=True),
    Case("client", platform_aggregates=False),
]


def run_test(cases, rounds, timeout):
    """The test flow. Returns the error per case, None if it passed."""
    step("Connecting to the sandbox")
    sandbox = steps.connect(cases)

    step("Running the query")
    query = steps.run_query(sandbox)

    step("Creating the project")
    project = steps.create_project(sandbox, query, rounds)

    results = {}
    for case in cases:
        step(f"Case {case.name}")
        results[case.name] = run_case(sandbox, project, case, timeout)
    return results


def run_case(sandbox, project, case, timeout):
    try:
        training = steps.run_training(sandbox, project, case, timeout)
        model = steps.check_model(sandbox, training)
        steps.publish_model(sandbox, model)
    except TestFailure as e:
        print(f"    FAILED: {e}", file=sys.stderr, flush=True)
        return e
    return None


def step(message):
    print(f"\n==> {message}", flush=True)


def positive(number_type):
    def parse(text):
        value = number_type(text)
        if not 0 < value < float("inf"):
            raise ValueError
        return value
    parse.__name__ = f"positive {number_type.__name__}"
    return parse


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", choices=[case.name for case in CASES], dest="cases",
                        help="who aggregates, can be repeated (default: all cases)")
    parser.add_argument("--rounds", type=positive(int), default=2, help="federated rounds (default: %(default)s)")
    parser.add_argument("--timeout", type=positive(float), default=20, metavar="MINUTES",
                        help="time limit per training (default: %(default)s)")
    return parser.parse_args()


def main():
    args = parse_args()
    cases = [case for case in CASES if not args.cases or case.name in args.cases]
    start = time.monotonic()
    try:
        results = run_test(cases, args.rounds, args.timeout * 60)
    except TestFailure as e:
        print(f"\nFAILED: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAborted", file=sys.stderr)
        return 1

    step(f"Results after {(time.monotonic() - start) / 60:.1f} minutes")
    for name, error in results.items():
        print(f"    {name:<10} {'FAILED' if error else 'passed'}")
    return 1 if any(results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
