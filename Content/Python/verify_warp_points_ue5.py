"""
Verifica visualmente na Unreal Engine 5 a matriz warp_converter (pixel <-> mundo 3D)
gerada para os mapas operacionais da Mina do Pico (OP1_SAPECADO e OP2_CIANITA).

Uso no console Python da UE5:
    import verify_warp_points_ue5 as vw
    vw.spawn_warp_markers("OP1_SAPECADO")          # spawna P1..P10 na viewport
    vw.test_pixel("OP1_SAPECADO", 1851.3, 711.6)   # testa um pixel clicado na imagem
    vw.clear_warp_markers()                        # remove todos os marcadores WarpCheck_*
"""

from __future__ import annotations

import os
import re

try:
    import unreal
except ImportError:
    unreal = None

BASE_MASTER_DIR = "/home/simulation-pc/Desktop/Estagio/VR - Mining 789D/code/Outputs_Textures/MASTER_2026"
SIRV_PARAMS_DIR = "/home/simulation-pc/codigos/SIRV-Simulator/sirv_ros_pkgs/sirv_cat793fsim/sirv_CAT793FSim/params"

PATHS = {
    "OP1_SAPECADO": {
        "txt": os.path.join(BASE_MASTER_DIR, "warp_10_pontos_OP1_SAPECADO_2026.txt"),
        "yaml": os.path.join(SIRV_PARAMS_DIR, "CAT789DSimulator_Pico2026_OP1_Sapecado.yaml"),
    },
    "OP2_CIANITA": {
        "txt": os.path.join(BASE_MASTER_DIR, "warp_10_pontos_OP2_CIANITA_2026.txt"),
        "yaml": os.path.join(SIRV_PARAMS_DIR, "CAT789DSimulator_Pico2026_OP2_Cianita.yaml"),
    },
}

MARKER_PREFIX = "WarpCheck_"
MARKER_FOLDER = "WarpCheck_Temp"


def _load_warp_params_from_yaml(yaml_path: str) -> tuple[list[float], list[float]]:
    """Lê Rot_Trans (6 floats) e Scale ([sx, sy]) do YAML ROS 2 usando apenas stdlib."""
    if not os.path.exists(yaml_path):
        raise FileNotFoundError(f"YAML não encontrado: {yaml_path}")

    rot_trans: list[float] = []
    scale: list[float] = [1.0, 1.0]
    in_rot_trans = False

    with open(yaml_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            if stripped.startswith("Rot_Trans:"):
                in_rot_trans = True
                inline = re.search(r"\[(.*?)\]", stripped)
                if inline:
                    rot_trans = [float(x.strip()) for x in inline.group(1).split(",") if x.strip()]
                    in_rot_trans = False
                continue

            if in_rot_trans:
                if stripped.startswith("-"):
                    val_str = stripped[1:].split("#")[0].strip()
                    rot_trans.append(float(val_str))
                    if len(rot_trans) == 6:
                        in_rot_trans = False
                    continue
                in_rot_trans = False

            if stripped.startswith("Scale:"):
                m = re.search(r"\[(.*?)\]", stripped)
                if m:
                    vals = [float(x.strip()) for x in m.group(1).split(",") if x.strip()]
                    if len(vals) >= 2:
                        scale = vals[:2]

    if len(rot_trans) != 6:
        raise ValueError(f"Esperados 6 valores em Rot_Trans em {yaml_path}, encontrados {len(rot_trans)}.")

    return rot_trans, scale


def _parse_warp_table(txt_path: str) -> list[dict]:
    """Lê os 10 pontos (P1..P10) do arquivo warp_10_pontos_*_2026.txt."""
    if not os.path.exists(txt_path):
        raise FileNotFoundError(f"Tabela não encontrada: {txt_path}")

    points = []
    pattern = re.compile(
        r"^(P\d+)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+"
        r"([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*(.*)$"
    )
    with open(txt_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("ID"):
                continue
            m = pattern.match(line)
            if m:
                points.append({
                    "id": m.group(1),
                    "px": float(m.group(2)),
                    "py": float(m.group(3)),
                    "expected_m": (float(m.group(4)), float(m.group(5)), float(m.group(6))),
                    "desc": m.group(7).strip(),
                })
    return points


def _apply_warp(px: float, py: float, rot_trans: list[float], scale: list[float]) -> tuple[float, float]:
    """Aplica exatamente a mesma equação C++ de CAT793FSimulator::warp_converter (resultado em metros)."""
    a, b, c, d, e, f = rot_trans
    x_in = px * scale[0]
    y_in = py * scale[1]
    x_m = (a * x_in) + (b * y_in) + c
    y_m = (d * x_in) + (e * y_in) + f
    return x_m, y_m


def _require_unreal() -> None:
    if unreal is None:
        raise RuntimeError("Este script deve ser executado dentro do console Python da Unreal Engine 5.")


def _project_to_ground(
    world,
    x_cm: float,
    y_cm: float,
    ref_z_cm: float,
    trace_up: float = 40000.0,
    trace_down: float = 40000.0,
) -> float:
    """Executa Line Trace vertical para projetar o marcador na cota exata Z do terreno."""
    start = unreal.Vector(x_cm, y_cm, ref_z_cm + trace_up)
    end = unreal.Vector(x_cm, y_cm, ref_z_cm - trace_down)
    try:
        hit = unreal.SystemLibrary.line_trace_single(
            world,
            start,
            end,
            unreal.TraceTypeQuery.TRACE_TYPE_QUERY1,
            True,
            [],
            unreal.DrawDebugTrace.NONE,
            True,
        )
        if hit is not None:
            if isinstance(hit, tuple):
                b_hit, out_hit = hit[0], hit[1]
                if b_hit:
                    return float(out_hit.impact_point.z)
            elif hasattr(hit, "impact_point"):
                return float(hit.impact_point.z)
    except Exception:
        pass
    return float(ref_z_cm)


def _spawn_marker(
    actor_subsystem,
    world,
    label: str,
    x_cm: float,
    y_cm: float,
    z_cm: float,
    folder: str = MARKER_FOLDER,
) -> None:
    """Spawna uma esfera 3D (12 m) e um rótulo TextRender legível da vista Top."""
    sphere_loc = unreal.Vector(x_cm, y_cm, z_cm)
    sphere_actor = actor_subsystem.spawn_actor_from_class(unreal.StaticMeshActor, sphere_loc, unreal.Rotator())
    sphere_actor.set_actor_label(f"{MARKER_PREFIX}{label}")
    sphere_actor.set_actor_scale3d(unreal.Vector(12.0, 12.0, 12.0))
    try:
        sphere_actor.set_folder_path(folder)
    except Exception:
        pass

    sphere_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Sphere")
    sm_comp = sphere_actor.get_component_by_class(unreal.StaticMeshComponent)
    if sm_comp and sphere_mesh:
        sm_comp.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        sm_comp.set_static_mesh(sphere_mesh)
        try:
            sm_comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            sphere_actor.set_actor_enable_collision(False)
        except Exception:
            pass

    text_rot = unreal.Rotator()
    text_rot.roll = 0.0
    text_rot.pitch = 90.0
    text_rot.yaw = -90.0
    text_loc = unreal.Vector(x_cm, y_cm, z_cm + 1800.0)
    text_actor = actor_subsystem.spawn_actor_from_class(unreal.TextRenderActor, text_loc, text_rot)
    text_actor.set_actor_label(f"{MARKER_PREFIX}Label_{label}")
    try:
        text_actor.set_folder_path(folder)
    except Exception:
        pass

    text_comp = text_actor.get_component_by_class(unreal.TextRenderComponent)
    if text_comp:
        text_comp.set_text(label)
        text_comp.set_world_size(2500.0)
        text_comp.set_text_render_color(unreal.Color(255, 230, 0, 255))
        text_comp.set_horizontal_alignment(unreal.HorizTextAligment.EHTA_CENTER)
        text_comp.set_vertical_alignment(unreal.VerticalTextAligment.EVRTA_TEXT_CENTER)


def clear_warp_markers() -> int:
    """Remove todos os marcadores temporários cujo rótulo começa com 'WarpCheck_'."""
    _require_unreal()
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    for actor in list(actor_subsystem.get_all_level_actors()):
        if actor.get_actor_label().startswith(MARKER_PREFIX):
            actor_subsystem.destroy_actor(actor)
            removed += 1
    print(f"[WarpCheck] {removed} marcador(es) temporário(s) removido(s).")
    return removed


def spawn_warp_markers(op_key: str = "OP1_SAPECADO", clear_existing: bool = True) -> None:
    """Converte P1..P10 pelo YAML, imprime o resíduo e spawna os marcadores na UE5."""
    _require_unreal()
    if op_key not in PATHS:
        raise ValueError(f"op_key inválido: {op_key}. Use 'OP1_SAPECADO' ou 'OP2_CIANITA'.")

    if clear_existing:
        clear_warp_markers()

    cfg = PATHS[op_key]
    rot_trans, scale = _load_warp_params_from_yaml(cfg["yaml"])
    pts = _parse_warp_table(cfg["txt"])

    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    editor_subsystem = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
    world = editor_subsystem.get_editor_world()

    print(f"\n[WarpCheck] === {op_key} ({len(pts)} pontos) ===")
    print(f"[WarpCheck] Rot_Trans = {rot_trans} | Scale = {scale}")

    import math
    max_err = 0.0
    for pt in pts:
        x_m, y_m = _apply_warp(pt["px"], pt["py"], rot_trans, scale)
        exp_x, exp_y, exp_z = pt["expected_m"]
        err_m = math.hypot(x_m - exp_x, y_m - exp_y)
        max_err = max(max_err, err_m)

        x_cm, y_cm = x_m * 100.0, y_m * 100.0
        z_cm = _project_to_ground(world, x_cm, y_cm, exp_z * 100.0)
        _spawn_marker(actor_subsystem, world, pt["id"], x_cm, y_cm, z_cm)

        print(
            f"  {pt['id']}: px=({pt['px']:.1f}, {pt['py']:.1f}) -> "
            f"Warp=({x_m:.3f}, {y_m:.3f}) m | Esperado=({exp_x:.3f}, {exp_y:.3f}) m | "
            f"Erro={err_m:.4f} m | UE5=({x_cm:.1f}, {y_cm:.1f}, {z_cm:.1f}) cm"
        )

    print(f"[WarpCheck] Concluído! Erro máximo 2D = {max_err:.5f} m. Use clear_warp_markers() para limpar.\n")


def test_pixel(
    op_key: str,
    px: float,
    py: float,
    tag: str = "TEST",
    ref_z_cm: float = 0.0,
) -> tuple[float, float, float]:
    """Converte um pixel arbitrário (px, py) pelo YAML, projeta no terreno e spawna o marcador."""
    _require_unreal()
    if op_key not in PATHS:
        raise ValueError(f"op_key inválido: {op_key}. Use 'OP1_SAPECADO' ou 'OP2_CIANITA'.")

    rot_trans, scale = _load_warp_params_from_yaml(PATHS[op_key]["yaml"])
    x_m, y_m = _apply_warp(px, py, rot_trans, scale)
    x_cm, y_cm = x_m * 100.0, y_m * 100.0

    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    editor_subsystem = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
    world = editor_subsystem.get_editor_world()
    z_cm = _project_to_ground(world, x_cm, y_cm, ref_z_cm)

    _spawn_marker(actor_subsystem, world, tag, x_cm, y_cm, z_cm)
    print(
        f"[WarpCheck] Pixel ({px:.2f}, {py:.2f}) [{op_key}] -> "
        f"Mundo = ({x_m:.3f}, {y_m:.3f}) m | UE5 = ({x_cm:.1f}, {y_cm:.1f}, {z_cm:.1f}) cm (tag='{tag}')"
    )
    return x_cm, y_cm, z_cm
