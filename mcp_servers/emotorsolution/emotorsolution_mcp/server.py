"""Local stdio MCP adapter for saved eMotorSolution results and optional Back EMF jobs."""

import argparse
from base64 import b64encode
import json
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations

from .cli import add_root_arguments, configured_services, select_result
from .efficiency_studies import EFFICIENCY_ID, plan_efficiency_map as build_efficiency_plan
from .jobs import BackEmfStudies, RESULT_ID
from .motor_studies import MotorStudies
from .service import ProjectResults, ResultError


def _call(operation, *args):
    try:
        return operation(*args)
    except ResultError as error:
        raise ToolError(str(error)) from error


def create_server(service: ProjectResults, studies: BackEmfStudies | None = None) -> FastMCP:
    server = FastMCP("emotorsolution")
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    write_only_local = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=read_only)
    def get_capabilities() -> dict[str, Any]:
        """Describe saved results, plot presets, and whether a local Back EMF queue is configured."""
        return service.get_capabilities() | {"back_emf_execution_enabled": studies is not None,
                                             "efficiency_map_execution_enabled": studies is not None}

    @server.tool(annotations=read_only)
    def inspect_project(project_path: str | None = None, job_id: str | None = None) -> dict[str, Any]:
        """Read a project JSON under the read root, or the work copy from a completed job."""
        selected, project = _call(select_result, service, studies, project_path, job_id)
        return _call(selected.inspect_project, project)

    @server.tool(annotations=read_only)
    def summarize_result(
        project_path: str | None = None, result_id: str = RESULT_ID, job_id: str | None = None
    ) -> dict[str, Any]:
        """Summarize saved results by project_path or job_id. Back EMF includes cogging metrics when rotor torque is saved."""
        selected, project = _call(select_result, service, studies, project_path, job_id)
        return _call(selected.summarize_result, project, result_id)

    @server.tool(annotations=read_only)
    def get_efficiency_point(
        application: str, speed_rpm: float, torque_nm: float,
        project_path: str | None = None, job_id: str | None = None, result_id: str = EFFICIENCY_ID,
    ) -> dict[str, Any]:
        """Read one saved speed/torque point, its loss components and feasibility, without extrapolation."""
        selected, project = _call(select_result, service, studies, project_path, job_id)
        return _call(selected.efficiency_point, project, result_id, application, speed_rpm, torque_nm)

    @server.tool(annotations=read_only)
    def get_direct_loss_point(
        frequency_hz: float, current_rms_a: float, beta_deg: float,
        project_path: str | None = None, job_id: str | None = None, result_id: str = EFFICIENCY_ID,
    ) -> dict[str, Any]:
        """Read the full-motor stator, rotor and PM losses at one calculated direct FEM operating point."""
        selected, project = _call(select_result, service, studies, project_path, job_id)
        return _call(selected.direct_loss_point, project, result_id, frequency_hz, current_rms_a, beta_deg)

    @server.tool(annotations=write_only_local)
    def export_plot(
        project_path: str | None = None,
        result_id: str = RESULT_ID,
        preset: str | None = None,
        include_image: bool = False,
        job_id: str | None = None,
    ) -> Annotated[CallToolResult, dict[str, Any]]:
        """Export PNG and CSV, optionally with an inline image. Use cogging_torque for BackEMF or torque_vs_beta for Torque_vs_Current."""
        selected, project = _call(select_result, service, studies, project_path, job_id)
        export = _call(selected.export_plot, project, result_id, preset)
        if job_id is not None:
            export["job_id"] = job_id
        content = [TextContent(type="text", text=json.dumps(export, ensure_ascii=True))]
        if include_image:
            image = next(item for item in export["artifacts"] if item["mime_type"] == "image/png")
            png = Path(image["absolute_path"])
            if png.stat().st_size <= 512 * 1024:
                content.append(ImageContent(
                    type="image", mimeType="image/png", data=b64encode(png.read_bytes()).decode("ascii")
                ))
        return CallToolResult(content=content, structuredContent=export)

    if studies is not None:
        motors = MotorStudies(studies)

        @server.tool(annotations=write_only_local)
        def prepare_motor(motor_spec: str) -> dict[str, Any]:
            """Prepare a new PMSM project from an IEEJ Dmodel/D1 DXF or explicit full-slot/full-pole Line/Arc data."""
            return _call(motors.prepare_motor, motor_spec)

        @server.tool(annotations=write_only_local)
        def plan_motor_study(model_id: str, conditions_json: str) -> dict[str, Any]:
            """Plan Back EMF, dq and Current vs Torque on a prepared motor and one shared mesh."""
            return _call(motors.plan_motor_study, model_id, conditions_json)

        @server.tool(annotations=write_only_local)
        def plan_efficiency_map(source_job_id: str, conditions_json: str) -> dict[str, Any]:
            """Plan direct iron and PM loss calculations and an experimental NT map from a completed basic motor job."""
            return _call(build_efficiency_plan, studies, source_job_id, conditions_json)

        @server.tool(annotations=write_only_local)
        def plan_study(project_path: str, conditions_csv: str) -> dict[str, Any]:
            """Validate one CSV condition row for the registered IPM8P12S and save a Back EMF study plan."""
            return _call(studies.plan_study, project_path, conditions_csv)

        @server.tool(annotations=write_only_local)
        def submit_job(plan_id: str) -> dict[str, Any]:
            """Queue a Back EMF, basic characteristics or efficiency map plan and return the existing ID on re-submission."""
            return _call(studies.queue.submit_job, plan_id)

        @server.tool(annotations=read_only)
        def get_job(job_id: str) -> dict[str, Any]:
            """Get persistent job status, solver stage, and completed transient steps."""
            return _call(studies.queue.get_job, job_id)

        @server.tool(annotations=write_only_local)
        def cancel_job(job_id: str) -> dict[str, Any]:
            """Cancel a queued job or request cancellation of a running job at a solver stage boundary."""
            return _call(studies.queue.cancel_job, job_id)

        @server.tool(annotations=write_only_local)
        def resume_job(job_id: str) -> dict[str, Any]:
            """Retry a failed or cancelled job from the saved plan in a new working directory."""
            return _call(studies.queue.resume_job, job_id)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_root_arguments(parser)
    args = parser.parse_args()
    try:
        service, studies = configured_services(args)
    except ResultError as error:
        parser.error(str(error))
    create_server(service, studies).run(transport="stdio")


if __name__ == "__main__":
    main()
