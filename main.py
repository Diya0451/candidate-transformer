"""
main.py

Entry point for the Multi-Source Candidate Data Transformer pipeline.

Orchestrates: parse -> merge -> validate -> project -> write output.

Usage:
    python main.py
    python main.py --config config/config.json \\
                    --recruiter-csv input/recruiter.csv \\
                    --linkedin-json input/linkedin.json \\
                    --output output/candidates.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from merger.merge import merge_candidates
from parser.linkedin_parser import parse_linkedin_json
from parser.recruiter_parser import parse_recruiter_csv
from projector.projector import ProjectionError, project_profiles
from validator.validator import validate_profiles

logger = logging.getLogger("main")


def configure_logging(verbose: bool) -> None:
    """Configure root logging level/format.

    Default level is INFO; --verbose switches every module's logger to
    DEBUG, which surfaces matcher/merger decision-level detail (e.g.
    fuzzy-name match scores, per-field provenance reasoning) useful
    for debugging unexpected merges or missing data.
    """
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        force=True,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for the pipeline."""
    parser = argparse.ArgumentParser(
        description="Multi-Source Candidate Data Transformer"
    )
    parser.add_argument(
        "--recruiter-csv",
        default="input/recruiter.csv",
        help="Path to the recruiter CSV input file (default: %(default)s)",
    )
    parser.add_argument(
        "--linkedin-json",
        default="input/linkedin.json",
        help="Path to the LinkedIn JSON input file (default: %(default)s)",
    )
    parser.add_argument(
        "--config",
        default="config/config.json",
        help="Path to the projection runtime config (default: %(default)s)",
    )
    parser.add_argument(
        "--output",
        default="output/candidates.json",
        help="Path to write the final projected output JSON (default: %(default)s)",
    )
    parser.add_argument(
        "--fail-on-validation-error",
        action="store_true",
        help="Exit with a non-zero status if any merged profile fails schema validation.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable DEBUG-level logging (matcher/merger decision detail, e.g. fuzzy-match scores).",
    )
    return parser


def run_pipeline(
    recruiter_csv_path: str,
    linkedin_json_path: str,
    config_path: str,
    output_path: str,
    fail_on_validation_error: bool = False,
) -> int:
    """Run the full pipeline end-to-end.

    Returns:
        Process exit code (0 = success, 1 = fatal error).
    """
    # --- 1. Parse ---
    try:
        recruiter_records = parse_recruiter_csv(recruiter_csv_path)
    except FileNotFoundError as exc:
        logger.error("Fatal: %s", exc)
        return 1

    try:
        linkedin_records = parse_linkedin_json(linkedin_json_path)
    except (FileNotFoundError, ValueError) as exc:
        logger.error("Fatal: %s", exc)
        return 1

    all_records = recruiter_records + linkedin_records
    logger.info("Total raw records ingested: %d", len(all_records))

    if not all_records:
        logger.warning("No candidate records found in any source; nothing to do.")
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text("[]", encoding="utf-8")
        return 0

    # --- 2. Merge ---
    profiles = merge_candidates(all_records)
    profile_dicts = [p.to_dict() for p in profiles]
    logger.info("Merged into %d canonical candidate profile(s)", len(profile_dicts))

    # --- 3. Validate ---
    validation_errors = validate_profiles(profile_dicts)
    if validation_errors:
        logger.warning(
            "%d profile(s) failed schema validation:\n%s",
            len(validation_errors), "\n".join(validation_errors),
        )
        if fail_on_validation_error:
            logger.error("Fatal: validation errors present and --fail-on-validation-error set.")
            return 1
    else:
        logger.info("All profiles passed schema validation.")

    # --- 4. Project ---
    try:
        with open(config_path, encoding="utf-8") as f:
            config = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        logger.error("Fatal: could not load config file %r: %s", config_path, exc)
        return 1

    try:
        projected = project_profiles(profile_dicts, config)
    except ProjectionError as exc:
        logger.error("Fatal: projection failed: %s", exc)
        return 1

    # --- 5. Write output ---
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(json.dumps(projected, indent=2), encoding="utf-8")
    logger.info("Wrote %d projected candidate profile(s) to %s", len(projected), output_file)

    return 0


def main() -> None:
    """CLI entry point."""
    args = build_arg_parser().parse_args()
    configure_logging(args.verbose)
    exit_code = run_pipeline(
        recruiter_csv_path=args.recruiter_csv,
        linkedin_json_path=args.linkedin_json,
        config_path=args.config,
        output_path=args.output,
        fail_on_validation_error=args.fail_on_validation_error,
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
