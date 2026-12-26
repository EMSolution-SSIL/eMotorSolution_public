"""Product Python bridge for a full-slot/full-pole motor model."""

import json
import math
from pathlib import Path
import sys


def number(value, name, *, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number.")
    if integer and int(value) != value:
        raise ValueError(f"{name} must be an integer.")
    return int(value) if integer else float(value)


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8")


def build_motor(product_root, work):
    sys.path.insert(0, str(product_root))
    from eMotorSolution.Geometry import (
        apply_geometry, attach_motor_mapping, build_geometry, check_motor_symmetry, preview_geometry,
        save_geometry, validate_geometry,
    )
    from eMotorSolution.Project import Project

    spec = json.loads((work / "motor_spec.json").read_text(encoding="utf-8"))
    geometry = spec["geometry"]
    machine = spec["machine"]
    winding = spec["winding"]
    materials = spec["materials"]
    pole_count, slot_count = (number(machine[key], key, integer=True) for key in ("poles", "slots"))
    magnetization = spec["magnetization"]
    if magnetization not in ("inward", "outward"):
        raise ValueError("Select inward or outward magnetization.")
    if geometry["kind"] == "dmodel_dxf":
        from dmodel_geometry import DIMENSIONS_M, build_dmodel_geometry

        if (pole_count, slot_count) != (4, 24) or any(
            not math.isclose(number(machine["radii_mm"][key], key) / 1000, value, abs_tol=1e-8)
            for key, value in DIMENSIONS_M.items()
        ):
            raise ValueError("The IEEJ Dmodel adapter requires its 4-pole/24-slot CAD dimensions.")
        slot, rotor = build_dmodel_geometry(work / "source.dxf", materials, magnetization)
    elif geometry["kind"] == "d1_dxf":
        from Examples.CADGeometry.ieej_d1_rotor import build_d1_rotor
        from Examples.CADGeometry.ieej_d1_stator import build_d1_stator

        slot = build_d1_stator(work / "source.dxf", radial_split_fraction=0.5, opening_snap_tolerance_m=1e-6)
        rotor = build_d1_rotor(work / "source.dxf", magnet_material=materials["magnet"],
                              magnetization=magnetization, hole_material=materials["hole"])
    elif geometry["kind"] == "line_arc":
        slot, rotor = (build_geometry(json.loads((work / f"{name}_source.json").read_text(encoding="utf-8")))
                       for name in ("slot", "rotor"))
        mapping = rotor.metadata["motor"].copy()
        anchors = mapping["anchors"]
        start, end = anchors["pole_top_index"], anchors["pole_bottom_index"]
        if magnetization == "inward":
            start, end = end, start
        if len(mapping["regions"]["magnets"]) != 1:
            raise ValueError("The numeric adapter expects a single magnet per pole for radial polarity assignment.")
        mapping["materials"] = {"hole": materials["hole"], "magnet": materials["magnet"]}
        mapping["magnetizations"] = [{"coordination": "cartesian", "starting_point": start, "ending_point": end}]
        rotor = attach_motor_mapping(rotor, mapping)
    else:
        raise ValueError("Select the Dmodel or D1 DXF adapter, or the explicit Line/Arc adapter.")

    template = json.loads((product_root / "Examples" / "Dmodel" / "Dmodel.json").read_text(encoding="utf-8"))
    template["analyses"] = {}
    if "phase_resistance_ohm" in winding:
        template["stator"].setdefault("conductor", {}).update(
            _coil_resistance_per_phase_expression=str(number(winding["phase_resistance_ohm"], "phase resistance")),
            _coil_resistance_per_phase_unit="Ohm",
        )
    project = Project(str(work / "Project.json"))
    error = project.load_props_dict(template)
    if error is not None:
        raise RuntimeError(str(error))
    script = work / "Scripts" / "main.py"
    script.parent.mkdir()
    script.write_text("# Model settings are stored as data in Project.json.\n", encoding="utf-8")

    project.machine.type.set_pole_number(pole_count)
    project.stator.slot.set_slot_number(slot_count)
    dimensions = ("rotor_inner_radius", "rotor_outer_radius", "stator_inner_radius", "stator_outer_radius")
    for dimension in dimensions:
        value = number(machine["radii_mm"][dimension], dimension)
        getattr(project.machine.dimension, f"set_{dimension}")(value, "mm")
    for role in ("stator_steel", "rotor_steel", "conductor", "magnet", "hole"):
        name = materials[role]
        if name not in template["materials"]:
            raise ValueError(f"Material {name!r} for {role} does not exist in the Dmodel material catalog.")
    if winding["layer"] not in ("Concentrated", "Single"):
        raise ValueError("Select Concentrated or Single three-phase winding.")
    wind = project.stator.winding
    wind.set_phase_number(3)
    wind.set_layer_configuration(winding["layer"])
    wind.set_turns_per_coil(number(winding["turns_per_coil"], "turns per coil", integer=True))
    wind.set_parallel_paths(number(winding["parallel_paths"], "parallel paths", integer=True))
    coil_span = number(winding["coil_span"], "coil span", integer=True)
    if winding["layer"] == "Concentrated" and coil_span != 1:
        raise ValueError("Concentrated winding requires a coil span of one slot.")
    if winding["layer"] == "Single" and coil_span * pole_count != slot_count:
        raise ValueError("The single-layer winding requires a full-pitch coil span.")
    if wind.coil_span != coil_span:
        wind.set_coil_span(coil_span)
    project.stator.lamination.set_stack_length(number(machine["stack_length_mm"], "stack length"), "mm")
    project.stator.lamination.set_lamination_material(materials["stator_steel"])
    project.rotor.lamination.set_lamination_material(materials["rotor_steel"])
    project.stator.conductor.conductor_material = materials["conductor"]

    project.mesh.segmentation = True
    project.mesh.silent = True
    project.mesh.set_radial_divisions(3)
    project.mesh.set_tangential_divisions(number(spec["tangential_divisions"], "mesh divisions", integer=True))
    if geometry["kind"] != "dmodel_dxf":
        for key, value in {"rotor_surface_layer": .0001, "max_element_size": .005,
                           "stator_core_dist_min": .001, "stator_core_dist_max": .006,
                           "stator_core_size_min": .001, "stator_core_size_max": .004,
                           "stator_windings": .003, "stator_wedge": .002, "stator_shaft": .005}.items():
            getattr(project.mesh, f"set_{key}")(value)

    checks = {}
    for name, document in (("slot", slot), ("rotor", rotor)):
        save_geometry(document, work / f"{name}.emsgeom")
        preview_geometry(document, work / f"{name}.svg")
        numeric = document.to_dict()
        numeric["unit"] = "mm"
        numeric["points"] = {key: [x * 1000, y * 1000] for key, (x, y) in document.points.items()}
        numeric["metadata"] = {"motor": numeric["metadata"]["motor"]}
        write_json(work / f"{name}_dimensions.json", numeric)
        areas = validate_geometry(document).areas_m2
        apply_geometry(project, document, dry_run=True)
        apply_geometry(project, document, dry_run=False)
        symmetry = check_motor_symmetry(document, project=project, policy={"geometry_tolerance_m": 1e-6})
        if not symmetry["ok"]:
            raise ValueError(f"{name}: {symmetry['diagnostics']}")
        checks[name] = {"area_m2": areas, "symmetry": symmetry, "mapping": document.metadata["motor"]}
        if geometry["kind"] == "dmodel_dxf":
            checks[name]["conversion"] = document.metadata["dmodel_conversion"]
            checks[name]["dxf_reconciliation"] = document.metadata.get("import_reconciliation", {})

    project.mesh.validate_mesh_generation_sources()
    validation = project.validate()
    if not validation or not validation.get("status"):
        raise RuntimeError(f"Model validation failed: {validation}")
    project.save()
    write_json(work / "geometry_report.json", {
        "geometry_kind": geometry["kind"],
        "poles": pole_count, "slots": slot_count, "sector_poles": project.mesh.num_meshed_poles,
        "tangential_divisions": project.mesh.tangential_divisions,
        "machine": machine, "winding": winding, "materials": materials, "magnetization": magnetization,
        "geometry_checks": checks,
    })


if __name__ == "__main__":
    build_motor(Path(sys.argv[1]), Path(sys.argv[2]))
