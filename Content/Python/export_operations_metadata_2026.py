"""
Reexporta splines e zonas de velocidade do nível aberto (MVG_SIMULATION_2026)
para o arquivo Operations_Metadata_2026.json usando apenas stdlib + unreal.

Uso no console Python da UE5 (com o nível MVG_SIMULATION_2026 aberto):
    import export_operations_metadata_2026 as eom
    eom.export_metadata()
"""

from __future__ import annotations

import json
import math
import os

try:
    import unreal
except ImportError:
    unreal = None

METADATA_JSON_PATH = (
    "/home/simulation-pc/Desktop/Estagio/VR - Mining 789D/code/"
    "Outputs_Textures/MASTER_2026/Operations_Metadata_2026.json"
)

OP_SPECS = {
    "OP1_SAPECADO": {
        "route_label": "Pontalete_Auto_R01_Sapecado",
        "zone_descarga_label": "SpeedZone_Britador_Descarga",
        "zone_carga_label": "SpeedZone_Sapecado_Carga",
        "higher_z_is_descarga": True,
    },
    "OP2_CIANITA": {
        "route_label": "Pontalete_Auto_R02_Cianita",
        "zone_descarga_label": "SlipZone_Descarga_Cianita",
        "zone_carga_label": "SlipZone_Carga_Rejeito",
        "higher_z_is_descarga": False,
    },
}


def _require_unreal() -> None:
    if unreal is None:
        raise RuntimeError("Este script deve ser executado dentro do console Python da Unreal Engine 5.")


def _find_actor_by_label(all_actors: list, label: str):
    for actor in all_actors:
        if actor.get_actor_label() == label:
            return actor
    return None


def _get_spline_component(actor):
    if actor is None:
        return None
    comp = actor.get_component_by_class(unreal.SplineComponent)
    if comp is not None:
        return comp
    comps = actor.get_components_by_class(unreal.SplineComponent)
    return comps[0] if comps else None


def _extract_spline_control_points(spline_comp) -> list[list[float]]:
    n_pts = spline_comp.get_number_of_spline_points()
    pts = []
    for i in range(n_pts):
        loc = spline_comp.get_location_at_spline_point(i, unreal.SplineCoordinateSpace.WORLD)
        pts.append([float(loc.x), float(loc.y), float(loc.z)])
    return pts


def _extract_dense_spline_points(spline_comp, step_cm: float = 200.0) -> tuple[list[list[float]], float]:
    total_len_cm = float(spline_comp.get_spline_length())
    dense = []
    dist = 0.0
    while dist < total_len_cm:
        loc = spline_comp.get_location_at_distance_along_spline(dist, unreal.SplineCoordinateSpace.WORLD)
        dense.append([float(loc.x), float(loc.y), float(loc.z)])
        dist += step_cm

    end_loc = spline_comp.get_location_at_distance_along_spline(total_len_cm, unreal.SplineCoordinateSpace.WORLD)
    dense.append([float(end_loc.x), float(end_loc.y), float(end_loc.z)])
    return dense, total_len_cm


def _world_cm_to_pixels(
    xyz_cm: list[float],
    origin_uu: list[float],
    scale_uu_per_px: list[float],
    crop_box_px: list[int],
) -> tuple[list[float], list[float]]:
    full_x = (xyz_cm[0] - origin_uu[0]) / scale_uu_per_px[0]
    full_y = (xyz_cm[1] - origin_uu[1]) / scale_uu_per_px[1]
    crop_x = full_x - crop_box_px[0]
    crop_y = full_y - crop_box_px[1]
    return [round(full_x, 3), round(full_y, 3)], [round(crop_x, 3), round(crop_y, 3)]


def export_metadata(json_path: str = METADATA_JSON_PATH, dense_step_cm: float = 200.0) -> None:
    """Atualiza Operations_Metadata_2026.json com splines e zonas do nível aberto."""
    _require_unreal()
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"Metadados base não encontrados: {json_path}")

    with open(json_path, "r", encoding="utf-8") as f:
        metadata = json.load(f)

    origin_uu = metadata["landscape_origin_uu"]
    scale_uu = metadata["landscape_scale_uu_per_px"]

    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    all_actors = list(actor_subsystem.get_all_level_actors())

    print("\n=== EXPORTANDO METADADOS OPERACIONAIS 2026 ===")
    for op_key, spec in OP_SPECS.items():
        op = metadata["operations"][op_key]
        route_actor = _find_actor_by_label(all_actors, spec["route_label"])
        spline_comp = _get_spline_component(route_actor)
        if spline_comp is None:
            raise RuntimeError(f"[{op_key}] Ator/Spline não encontrado: {spec['route_label']}")

        ctrl_pts = _extract_spline_control_points(spline_comp)
        dense_pts, total_len_cm = _extract_dense_spline_points(spline_comp, step_cm=dense_step_cm)
        if len(ctrl_pts) < 2:
            raise RuntimeError(f"[{op_key}] Spline '{spec['route_label']}' possui menos de 2 pontos.")

        p0, p_end = ctrl_pts[0], ctrl_pts[-1]
        if spec["higher_z_is_descarga"]:
            descarga_xyz, carga_xyz = (p0, p_end) if p0[2] >= p_end[2] else (p_end, p0)
        else:
            descarga_xyz, carga_xyz = (p0, p_end) if p0[2] <= p_end[2] else (p_end, p0)

        op["routes"][0]["label"] = spec["route_label"]
        op["routes"][0]["length_m"] = round(total_len_cm / 100.0, 2)
        op["routes"][0]["control_points_world"] = ctrl_pts
        op["routes"][0]["dense_points_world"] = dense_pts

        crop_box = op["crop_box_px"]
        for pt_entry in op["points"]:
            role = pt_entry.get("role", "")
            target_xyz = descarga_xyz if role == "descarga" else carga_xyz
            full_px, crop_px = _world_cm_to_pixels(target_xyz, origin_uu, scale_uu, crop_box)
            pt_entry["world_xyz"] = target_xyz
            pt_entry["full_texture_px"] = full_px
            pt_entry["crop_px"] = crop_px

        updated_zones = []
        for zone_label in (spec["zone_descarga_label"], spec["zone_carga_label"]):
            z_actor = _find_actor_by_label(all_actors, zone_label)
            z_spline = _get_spline_component(z_actor)
            if z_spline is None:
                raise RuntimeError(f"[{op_key}] Zona/Spline não encontrada: {zone_label}")
            z_pts = _extract_spline_control_points(z_spline)
            z_tags = [str(t) for t in z_actor.tags]
            updated_zones.append({
                "label": zone_label,
                "tags": z_tags,
                "points_world": z_pts,
            })
        op["zones"] = updated_zones

        print(
            f"[{op_key}] '{spec['route_label']}': {len(ctrl_pts)} ctrl_pts | "
            f"{len(dense_pts)} dense_pts | {op['routes'][0]['length_m']:.2f} m"
        )
        print(f"          Descarga: {[round(v, 2) for v in descarga_xyz]} | Carga: {[round(v, 2) for v in carga_xyz]}")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    print(f"=== Metadados salvos em: {json_path} ===\n")
