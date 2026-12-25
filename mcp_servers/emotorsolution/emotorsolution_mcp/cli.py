"""JSON CLI for the same operations exposed over MCP."""

import argparse
import json
from pathlib import Path

from .efficiency_studies import plan_efficiency_map
from .jobs import BackEmfConfig, BackEmfStudies, RESULT_ID
from .motor_studies import MotorStudies
from .service import ProjectResults, ResultError


def add_root_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--read-root", required=True, type=Path, help="Directory containing saved input projects")
    parser.add_argument("--output-root", required=True, type=Path, help="Directory for new export folders")
    parser.add_argument("--back-emf-config", type=Path, help="Enable the Back EMF queue using this local TOML file")


def configured_services(args) -> tuple[ProjectResults, BackEmfStudies | None]:
    service = ProjectResults(args.read_root, args.output_root)
    studies = BackEmfStudies(service, BackEmfConfig.load(args.back_emf_config)) if args.back_emf_config else None
    return service, studies


def require_studies(studies: BackEmfStudies | None) -> BackEmfStudies:
    if studies is None:
        raise ResultError("EXECUTION_DISABLED", "Configure the server with --back-emf-config to access jobs.")
    return studies


def select_result(
    service: ProjectResults, studies: BackEmfStudies | None, project_path: str | None, job_id: str | None
) -> tuple[ProjectResults, str]:
    if (project_path is None) == (job_id is None):
        raise ResultError("RESULT_SELECTION_INVALID", "Provide exactly one of project_path and job_id.")
    if job_id is not None:
        enabled = require_studies(studies)
        selected = enabled.result_service(job_id)
        return selected, Path(enabled.queue.get_job(job_id)["result_project"]).name
    return service, project_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_root_arguments(parser)
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("get-capabilities")
    inspect = commands.add_parser("inspect-project")
    summarize = commands.add_parser("summarize-result")
    export = commands.add_parser("export-plot")
    for command in (inspect, summarize, export):
        command.add_argument("project_path", nargs="?")
        command.add_argument("--job-id")
    for command in (summarize, export):
        command.add_argument("result_id", nargs="?")
        command.add_argument("--result-id", dest="named_result_id")
    export.add_argument("--preset")
    plan = commands.add_parser("plan-study")
    plan.add_argument("project_path")
    plan.add_argument("conditions_csv")
    commands.add_parser("prepare-motor").add_argument("motor_spec")
    basic = commands.add_parser("plan-motor-study")
    basic.add_argument("model_id")
    basic.add_argument("conditions_json")
    efficiency = commands.add_parser("plan-efficiency-map")
    efficiency.add_argument("source_job_id")
    efficiency.add_argument("conditions_json")
    commands.add_parser("submit-job").add_argument("plan_id")
    for name in ("get-job", "cancel-job", "resume-job"):
        commands.add_parser(name).add_argument("job_id")
    args = parser.parse_args()

    try:
        service, studies = configured_services(args)
        if args.operation == "get-capabilities":
            result = service.get_capabilities() | {"back_emf_execution_enabled": studies is not None,
                                                   "efficiency_map_execution_enabled": studies is not None}
        elif args.operation in ("inspect-project", "summarize-result", "export-plot"):
            selected, project = select_result(service, studies, args.project_path, args.job_id)
            if args.operation == "inspect-project":
                result = selected.inspect_project(project)
            else:
                result_id = args.named_result_id or args.result_id or RESULT_ID
                if args.operation == "summarize-result":
                    result = selected.summarize_result(project, result_id)
                else:
                    result = selected.export_plot(project, result_id, preset=args.preset)
        else:
            planned = require_studies(studies)
            if args.operation == "plan-study":
                result = planned.plan_study(args.project_path, args.conditions_csv)
            elif args.operation == "prepare-motor":
                result = MotorStudies(planned).prepare_motor(args.motor_spec)
            elif args.operation == "plan-motor-study":
                result = MotorStudies(planned).plan_motor_study(args.model_id, args.conditions_json)
            elif args.operation == "plan-efficiency-map":
                result = plan_efficiency_map(planned, args.source_job_id, args.conditions_json)
            elif args.operation == "submit-job":
                result = planned.queue.submit_job(args.plan_id)
            else:
                operations = {
                    "get-job": planned.queue.get_job,
                    "cancel-job": planned.queue.cancel_job,
                    "resume-job": planned.queue.resume_job,
                }
                result = operations[args.operation](args.job_id)
    except ResultError as error:
        print(json.dumps({"error": {"code": error.code, "message": error.message}}, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
