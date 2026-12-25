"""Stage the official D1 DXF and create local client setup files."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "mcp_servers" / "emotorsolution" / "examples"
D1_SHA256 = "51a8df3b9dd5318be3199f7137c662b9973739ee73dedd7a2d68072dab7c1a89"
SKILLS = ("emotor-basic-analysis", "emotor-loss-efficiency")


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def text(value):
    return json.dumps(str(value), ensure_ascii=False)


def require_file(path, name):
    resolved = path.resolve()
    if not resolved.is_file():
        raise ValueError(f"{name} does not exist: {resolved}")
    return resolved


def deployment(args):
    local = ROOT / ".local" / "d1"
    inputs = local / "inputs"
    solver = require_file(args.solver_python, "Product Python")
    gmsh = require_file(args.gmsh, "Gmsh entry point")
    product = args.product_root.resolve()
    require_file(product / "eMotorSolution" / "Project.py", "Product Project API")
    template = require_file(product / "Examples" / "IPM8P12S" / "IPM8P12S.json", "Registered reference project")
    require_file(template.parent / "Scripts" / "main.py", "Registered reference project script")
    cad_path = require_file(
        args.cad_dxf or product / "Tests" / "fixtures" / "ieej_motors" / "D1model_CAD.dxf", "IEEJ D1 DXF"
    )
    geometry = cad_path.read_bytes()
    if sha256(geometry).hexdigest() != D1_SHA256:
        raise ValueError("Expected the original millimetre D1model_CAD.dxf listed in the D1 guide.")
    spec = json.loads((EXAMPLES / "d1_motor_spec.json").read_text(encoding="utf-8"))
    spec["geometry"]["cad_path"] = "D1model_CAD.dxf"

    config = local / "study.toml"
    worker_settings = {
        "product_root": product.as_posix(), "solver_python": solver.as_posix(),
        "gmsh": gmsh.as_posix(), "template_project": template.as_posix(), "job_root": "jobs",
    }
    python = Path(sys.executable).resolve()
    server_args = [
        "-m", "emotorsolution_mcp.server", "--read-root", inputs.as_posix(),
        "--output-root", (local / "exports").as_posix(), "--back-emf-config", config.as_posix(),
    ]
    env = {"MPLCONFIGDIR": (local / "mpl-config").as_posix(), "PYTHONIOENCODING": "utf-8"}
    stdio = {"type": "stdio", "command": python.as_posix(), "args": server_args, "env": env}
    copilot = stdio | {"type": "local", "tools": ["*"]}
    codex = (
        "[mcp_servers.emotorsolution]\n"
        f"command = {text(python.as_posix())}\nargs = {json.dumps(server_args, ensure_ascii=False)}\n"
        "startup_timeout_sec = 30\ntool_timeout_sec = 180\n\n"
        "[mcp_servers.emotorsolution.env]\n"
        + "".join(f"{key} = {text(value)}\n" for key, value in env.items())
    )

    outputs = {
        inputs / "D1model_CAD.dxf": geometry,
        inputs / "d1_motor_spec.json": json_text(spec).encode(),
        inputs / "p3_basic_conditions.json": (EXAMPLES / "p3_basic_conditions.json").read_bytes(),
        inputs / "d1-efficiency-map.json": (EXAMPLES / "d1-efficiency-map.json").read_bytes(),
        config: "".join(f"{name} = {text(value)}\n" for name, value in worker_settings.items()).encode(),
        ROOT / ".codex" / "config.toml": codex.encode(),
        ROOT / ".mcp.json": json_text({"mcpServers": {"emotorsolution": stdio}}).encode(),
        ROOT / ".vscode" / "mcp.json": json_text({"servers": {"emotorsolution": stdio}}).encode(),
        local / "copilot-mcp.json": json_text({"mcpServers": {"emotorsolution": copilot}}).encode(),
    }
    folders = (".agents", ".claude", ".github")
    for name in SKILLS:
        canonical = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        installed = canonical.replace("](../../", "](../../../").encode()
        for folder in folders:
            outputs[ROOT / folder / "skills" / name / "SKILL.md"] = installed
    return outputs


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("product-root", "solver-python", "gmsh"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--cad-dxf", type=Path)
    args = parser.parse_args()
    try:
        outputs = deployment(args)
        for path, content in outputs.items():
            if not path.resolve().is_relative_to(ROOT):
                raise ValueError(f"Setup path leaves the checkout: {path}")
            if path.exists() and path.read_bytes() != content:
                raise ValueError(f"Existing file differs: {path}. Preserve it and merge this server or skill separately.")
        for path, content in outputs.items():
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(content)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("D1 configured. Run the worker with --back-emf-config .local/d1/study.toml.")


if __name__ == "__main__":
    main()
