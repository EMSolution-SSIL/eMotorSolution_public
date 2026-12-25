"""Convert direct loss runs to a bounded NT MotorROM map in product Python."""

from copy import deepcopy
import math
from pathlib import Path

from solver_back_emf import file_sha, stage

POINT_VALUES = (
    "torque_nm", "electrical_frequency_hz", "current_arms", "im0_arms", "beta_deg", "voltage_v",
    "output_power_w", "input_power_w", "copper_loss_w", "stator_iron_loss_w", "rotor_iron_loss_w",
    "iron_loss_w", "magnet_loss_w", "total_loss_w", "efficiency_percent", "dq_input_power_w",
    "power_balance_residual_w", "efficiency_pout_pin_percent",
)


def _close(a, b):
    return math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-8)


def _validated_point(data):
    status = data.get("point_status", "UNKNOWN")
    row = {"status": status, "feasible": data.get("feasible"), "converged": data.get("converged")}
    if status != "OK" or row["feasible"] is not True or row["converged"] is not True:
        return row | dict.fromkeys((*POINT_VALUES, "input_power_from_losses_w", "affects_operating_point_search"))
    for key in POINT_VALUES:
        value = data[key]
        if type(value) not in (int, float) or not math.isfinite(value):
            raise RuntimeError(f"NT returned a nonfinite quantity: {key}.")
        row[key] = value
    iron = row["stator_iron_loss_w"] + row["rotor_iron_loss_w"]
    losses = iron + row["magnet_loss_w"] + row["copper_loss_w"]
    pin, pout = row["input_power_w"], row["output_power_w"]
    inferred_input = pout + losses
    coupled = data["affects_operating_point_search"]
    expected_pin = row["dq_input_power_w"] if coupled else inferred_input
    if not (_close(row["iron_loss_w"], iron) and _close(losses, row["total_loss_w"])
            and inferred_input > 0 and pin > 0 and _close(pin, expected_pin)
            and _close(row["dq_input_power_w"] - inferred_input, row["power_balance_residual_w"])
            and _close(100 * pout / inferred_input, row["efficiency_percent"])
            and _close(100 * pout / pin, row["efficiency_pout_pin_percent"])):
        raise RuntimeError("NT output does not reconcile loss-based efficiency and native dq power.")
    row.update(input_power_from_losses_w=inferred_input, affects_operating_point_search=coupled)
    return row


def evaluate(case, bm, model_file, plan, cancel):
    from ems_motor_nt_frequency_loss import LossModelError
    from ems_motor_nt_loss import read_loss_model

    conditions = plan["conditions"]
    stage("nt_efficiency_map")
    expected_sha = file_sha(model_file)
    model = read_loss_model(model_file, purpose="experimental", expected_sha256=expected_sha)
    geo = bm["eMachineGeometry"]
    limits = case.efficiency_map_input
    limits["machine"].update(MachineName=geo["assemblyName"], No_Poles=geo["rotorPoleNumber"],
                             Coil_R=geo["coilResistancePerPhase"])
    limits["calculationConditions"].update(
        Vdc=conditions["vdc_v"], Im_max=max(bm["dataStructure"]["imValues"]),
        omega_max=max(conditions["speed_rpm"]), deltaOmega=min(conditions["speed_rpm"]),
        deltaIm=0.005, deltaIm_max=0.005, deltaBeta=1.0,
    )
    limits["calculationLimits"].update(
        Torque_max=max(conditions["torque_nm"]), Pout_max=max(conditions["torque_nm"]) *
        max(conditions["speed_rpm"]) * (2 * math.pi / 60),
    )
    limits["dataType"].update(type=1, IronLoss=0, BM_file="source_em2bm.json")
    limits["lossModel"].update(
        enabled=1, source="frequency_file", purpose=conditions["purpose"], components=["iron", "pm"],
        model_file=str(Path("Efficiency_Map") / model_file.name), expected_sha256=expected_sha,
    )
    all_rows, settings = [], {}
    count = plan["direct_cases"]
    for application in conditions["applications"]:
        case.efficiency_map_input["lossModel"]["application"] = application
        context = case.prepare_motor_rom()
        if context["integration"].get("application") != application:
            raise RuntimeError(f"NT configured a different loss application: {application}.")
        settings[application] = deepcopy(case.efficiency_map_input)
        for rpm in conditions["speed_rpm"]:
            for torque in conditions["torque_nm"]:
                if cancel.is_set():
                    raise RuntimeError("Cancellation requested during NT map evaluation.")
                request = {"application": application, "speed_rpm": rpm, "requested_torque_nm": torque}
                try:
                    data = context["motor_rom"].evaluate(
                        rpm, torque, "MIN_CURRENT", context["loss_model"], context["loss_model_parameters"],
                    )
                except LossModelError as error:
                    if error.code not in ("OUT_OF_DOMAIN", "OUT_OF_RANGE"):
                        raise
                    data = {"point_status": error.code, "converged": False, "feasible": False}
                if data.get("ok") is False or data.get("status", 0) not in (0, None):
                    message = str(data.get("message", "")).splitlines()
                    diagnostic = message[0] if message else ""
                    # NT 0.7.1 wraps rejected callback points in a status/error string.
                    if "INVALID_OPERATING_POINT: A point is not feasible." in diagnostic:
                        data = {"point_status": "INFEASIBLE", "feasible": False, "converged": None}
                    elif "INVALID_OPERATING_POINT: A point is not converged." in diagnostic:
                        data = {"point_status": "NOT_CONVERGED", "feasible": None, "converged": False}
                    elif "OUT_OF_DOMAIN:" in diagnostic:
                        data = {"point_status": "OUT_OF_DOMAIN", "feasible": False, "converged": None}
                    else:
                        raise RuntimeError(f"NT MotorROM failed at {request}: {diagnostic}")
                row = request | _validated_point(data)
                if row["efficiency_percent"] is not None:
                    expected_coupled = application == "combined_conductance"
                    if data.get("affects_operating_point_search") is not expected_coupled:
                        raise RuntimeError(f"NT ran a different loss application: {application}.")
                    loss = model.evaluate({
                        "electrical_frequency_hz": [row["electrical_frequency_hz"]],
                        "current_rms_a": [row["im0_arms"]], "beta_deg": [row["beta_deg"]],
                    })["components_w"]
                    partition = {key + "_w": values[0] for key, values in loss.items()}
                    if not (_close(row["stator_iron_loss_w"], partition["stator_eddy_w"] + partition["stator_hysteresis_w"])
                            and _close(row["rotor_iron_loss_w"], partition["rotor_eddy_w"] + partition["rotor_hysteresis_w"])
                            and _close(row["magnet_loss_w"], partition["pm_eddy_w"])):
                        raise RuntimeError("NT loss partition differs from the pinned frequency file.")
                    row.update(partition)
                all_rows.append(row)
                count += 1
                print(f"EMOTOR_PROGRESS {count}", flush=True)
    return all_rows, settings
