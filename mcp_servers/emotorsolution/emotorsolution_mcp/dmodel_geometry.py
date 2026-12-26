"""Reviewed geometry selection for the IEEJ Dmodel_CAD.dxf, in metres."""

from copy import deepcopy
from hashlib import sha256
import math
from pathlib import Path

from eMotorSolution.Geometry import (
    Curve, GeometryDocument, Region, attach_motor_mapping, partition_region, read_dxf,
    select_regions, split_at_x_axis, split_curve, transform_geometry, validate_geometry,
)
from eMotorSolution.Geometry.validation import endpoints

SOURCE_SHA256 = "6510797d992a520b0ccac3af590d5a8d96e203715c1961575f910d0ce2184de1"
DIMENSIONS_M = {
    "rotor_inner_radius": 0.008,
    "rotor_outer_radius": 0.0275,
    "stator_inner_radius": 0.028,
    "stator_outer_radius": 0.0561,
}


def _axis_vertices(doc, refs):
    return {point for ref in refs for point in endpoints(doc, ref) if doc.points[point][1] == 0}


def _axis_vertex(doc, refs):
    vertex, = _axis_vertices(doc, refs)
    return vertex


def _slot(original):
    # Full slot centered at global 7.5 degrees. The bore arcs between slots are excluded.
    path = ("c22", "-c84", "c23", "c63", "c64", "c65", "-c24", "-c93", "-c21")
    curves = {ref.lstrip("-"): original.curves[ref.lstrip("-")] for ref in path}
    keys = {key for curve in curves.values() for key in (curve.start, curve.end, curve.center) if key}
    points = {key: original.points[key] for key in keys}
    mouth_bottom = curves["c22"].start
    mouth_top = curves["c21"].start
    corrections = {}
    bore = DIMENSIONS_M["stator_inner_radius"]
    for key in (mouth_bottom, mouth_top):
        xy = points[key]
        radius = math.hypot(*xy)
        shift = abs(radius - bore)
        if shift > 1e-7:
            raise ValueError("Dmodel mouth position differs from the 28 mm nominal bore.")
        points[key] = tuple(v * bore / radius for v in xy)
        corrections[key] = shift
    points["opening_center"] = (0.0, 0.0)
    top, bottom = points[mouth_top], points[mouth_bottom]
    sweep = math.atan2(bottom[1], bottom[0]) - math.atan2(top[1], top[0])
    curves["opening"] = Curve("arc", mouth_top, mouth_bottom, "opening_center", sweep)
    doc = GeometryDocument(points, curves, {"slot": Region(path + ("opening",))},
                           deepcopy(original.metadata), original.tolerance_m)
    validate_geometry(doc).require_valid()
    doc = transform_geometry(doc, rotation_rad=-math.pi / 24)
    # One physical coil per slot. The auxiliary partitions satisfy the existing
    # slot adapter's alternatives. Partition the air neck at its narrow end.
    doc.curves["wedge_cut"] = Curve("line", curves["c21"].end, curves["c22"].end)
    doc = split_at_x_axis(doc)
    pieces = doc.metadata["axis_intersections"]["curve_pieces"]
    top = _axis_vertex(doc, pieces["wedge_cut"])
    bottom = _axis_vertex(doc, pieces["c64"])
    doc = partition_region(doc, "slot", pieces["wedge_cut"],
                           region_ids=["wedge", "single_layer_winding"])
    doc = split_curve(doc, "c23", fraction=0.5, point_id="mid_lower_wall")
    doc = split_curve(doc, "c24", fraction=0.5, point_id="mid_upper_wall")
    doc.curves["radial_cut"] = Curve("line", "mid_upper_wall", "mid_lower_wall")
    doc = split_at_x_axis(doc)
    cut = doc.metadata["axis_intersections"]["curve_pieces"]["radial_cut"]
    middle = _axis_vertex(doc, cut)
    doc = partition_region(doc, "single_layer_winding", cut,
                           region_ids=["top_winding", "bottom_winding"])
    doc.curves["axis_inner"] = Curve("line", top, middle)
    doc.curves["axis_outer"] = Curve("line", middle, bottom)
    doc = partition_region(doc, "single_layer_winding", ["axis_inner", "axis_outer"],
                           region_ids=["left_winding", "right_winding"])
    roles = {key: key for key in doc.regions}
    for key, region in doc.regions.items():
        doc.regions[key] = Region(region.outer, region.holes, key)
    doc.metadata["dmodel_conversion"] = {
        "source_sha256": SOURCE_SHA256,
        "slot_path": path,
        "rotation_deg": -7.5,
        "mouth_projection_distance_m": corrections,
        "air_neck_chord": [curves["c21"].end, curves["c22"].end],
        "winding_region": "single_layer_winding",
    }
    return attach_motor_mapping(doc, {
        "component": "stator_slot", "machine": {"pole_count": 4, "slot_count": 24},
        "anchors": {"opening_top_index": mouth_top, "opening_bottom_index": mouth_bottom,
                    "middle_top_index": top, "middle_bottom_index": bottom, "center_index": middle},
        "regions": roles,
    })


def _rotor(original, materials, magnetization):
    # From the verified original at 0.1 µm import tolerance: one flux barrier,
    # one enclosed magnet and three bolt holes. Region numbering is source-specific.
    holes, magnet = ["region0", "region2", "region3", "region4"], "region1"
    doc = transform_geometry(select_regions(original, holes + [magnet]), rotation_rad=-math.pi / 4)
    doc = split_at_x_axis(doc)
    inner, outer = sorted(_axis_vertices(doc, doc.regions[magnet].outer), key=lambda point: doc.points[point][0])
    start, end = (inner, outer) if magnetization == "outward" else (outer, inner)
    doc.metadata["dmodel_conversion"] = {
        "source_sha256": SOURCE_SHA256, "rotation_deg": -45.0,
        "flux_barrier": holes[0], "bolt_holes": holes[1:], "magnet": magnet,
    }
    return attach_motor_mapping(doc, {
        "component": "rotor_pole", "machine": {"pole_count": 4, "slot_count": 24},
        "anchors": {"pole_top_index": inner, "pole_bottom_index": outer},
        "regions": {"holes": holes, "magnets": [magnet]}, "collection_index": 0,
        "materials": {"hole": materials["hole"], "magnet": materials["magnet"]},
        "magnetizations": [{"coordination": "cartesian", "starting_point": start, "ending_point": end}],
    })


def build_dmodel_geometry(source: Path, materials: dict, magnetization: str):
    if sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Use the original IEEJ Dmodel_CAD.dxf with the documented SHA-256.")
    original = read_dxf(source, unit="m", tolerance_m=1e-7)
    return _slot(original), _rotor(original, materials, magnetization)
