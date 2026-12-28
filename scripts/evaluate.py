"""Run the evaluation and print a report. Exits with 1 when a quality gate fails.

Usage: python -m scripts.evaluate [--json]
"""

import argparse
import sys

from app.core.config import get_settings
from app.core.container import Container
from app.core.logging import configure_logging

GATES = {
    "routing_accuracy": 0.9,
    "hit_at_4": 0.9,
    "fact_recall": 0.85,
    "citation_accuracy": 0.85,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the raw result as JSON")
    options = parser.parse_args()

    settings = get_settings()
    configure_logging("WARNING", settings.log_format)
    container = Container(settings)
    try:
        container.bootstrap()
        report = container.evaluator.run()
    finally:
        container.close()

    if options.json:
        print(report.model_dump_json(indent=2))
    else:
        print(f"Cases: {report.cases}\n")
        print(f"{'Retrieval mode':<16}{'hit@1':>8}{'hit@4':>8}{'MRR':>8}")
        for mode, m in report.retrieval.items():
            print(f"{mode:<16}{m['hit_at_1']:>8.3f}{m['hit_at_4']:>8.3f}{m['mrr']:>8.3f}")
        print(f"\nRouting accuracy   {report.routing_accuracy:.3f}")
        for name, value in report.answers.items():
            print(f"{name.replace('_', ' ').capitalize():<19}{value:.3f}")
        print(f"\nFailures: {len(report.failures)}")
        for failure in report.failures:
            print(f"  - {failure}")

    measured = {
        "routing_accuracy": report.routing_accuracy,
        "hit_at_4": report.retrieval["hybrid_rerank"]["hit_at_4"],
        **report.answers,
    }
    missed = [f"{k} {measured[k]:.3f} < {v}" for k, v in GATES.items() if measured[k] < v]
    if missed:
        print("Quality gate failed: " + ", ".join(missed), file=sys.stderr)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
