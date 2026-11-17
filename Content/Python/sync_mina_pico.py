"""
Sincroniza, a partir dos Control Points da Landscape Spline, tudo o que depende do
traçado das duas rotas da Mina do Pico (Britador <-> Sapecado e Cianita <-> Usina):
  1. Pontaletes (Pontalete_BP) ao longo de cada rota;
  2. As 4 zonas BP_SpeedZone nas extremidades (2 Slip na Cianita + 2 padrão no Sapecado);
  3. Placas de velocidade (placa_20 e placa_50).

Pontaletes e placas são sempre apagados e recriados a cada execução. As zonas seguem
o parâmetro overwrite_zones de sync_mina_pico().
"""

import unreal
import math


# ==============================================================================
# CONSTANTES
# ==============================================================================

PONTALETE_AUTO_PREFIX = "Pontalete_Auto"
PONTALETE_TEMPLATE_PROPS = ["PlacedMesh", "placed_mesh", "Color1", "color1", "Color2", "color2", "Color3", "color3"]

SIGN_TAG = "AutoSpeedSign"
SIGN_FOLDER = "TrafficSigns_Auto"
SIGN_SCALE = 2.5                # escala das placas (1.0 = tamanho original do asset)
SIGN_OUTSIDE_OFFSET_CM = 120.0  # distância das placas para fora da linha dos pontaletes
PONTALETE_Z_OFFSET_CM = 40.0    # compensa o pivô da malha (MinZ=-45.3cm), deixando ~5cm cravado no chão

# Cada rota tem uma extremidade de Descarga e uma de Carga: (nome usado nos rótulos, nome da zona)
ROUTE_CIANITA = {
    "tag": "R02_Cianita",
    "is_slip": True,
    "loaded_exit_is_descent": True,  # saindo carregado da Carga, já se inicia a descida
    "descarga": ("Cianita_Descarga", "SlipZone_Descarga_Cianita"),
    "carga": ("Usina_Carga", "SlipZone_Carga_Rejeito"),
}
ROUTE_SAPECADO = {
    "tag": "R01_Sapecado",
    "is_slip": False,
    "loaded_exit_is_descent": False,
    "descarga": ("Britador_Descarga", "SpeedZone_Britador_Descarga"),
    "carga": ("Sapecado_Carga", "SpeedZone_Sapecado_Carga"),
}
ZONE_LABELS = {
    zone_label
    for route in (ROUTE_CIANITA, ROUTE_SAPECADO)
    for _, zone_label in (route["descarga"], route["carga"])
}

SEPARATOR = "=" * 69


# ==============================================================================
# UTILITÁRIOS GEOMÉTRICOS E DE TERRENO
# ==============================================================================

def dist_vec(a, b):
    return math.dist([a.x, a.y, a.z], [b.x, b.y, b.z])


def dist_3d(a, b):
    return dist_vec(a["world_loc"], b["world_loc"])


def try_set_property(actor, names, value):
    """
    Grava `value` em cada nome da lista (aliases PascalCase/snake_case da mesma propriedade),
    ignorando os que não existirem no ator.
    """
    for name in names:
        try:
            actor.set_editor_property(name, value)
        except Exception:
            pass


def try_set_tags(actor, tags):
    if not tags:
        return
    try:
        actor.tags = [unreal.Name(t) for t in tags]
    except Exception:
        pass


def load_blueprint_class(asset_path):
    asset = unreal.EditorAssetLibrary.load_asset(asset_path)
    return asset.generated_class() if asset else None


def get_all_landscape_control_points(splines_comp, max_scan_id=5000):
    """
    Recupera todos os objetos ULandscapeSplineControlPoint válidos pertencentes
    ao ULandscapeSplinesComponent informado.
    """
    control_points = []
    comp_transform = splines_comp.get_world_transform()

    for idx in range(max_scan_id):
        cp_name = f"LandscapeSplineControlPoint_{idx}"
        cp = unreal.find_object(splines_comp, cp_name)
        if cp is not None and unreal.SystemLibrary.is_valid(cp):
            try:
                local_loc = cp.get_editor_property("location")
                half_width = float(cp.get_editor_property("width"))
                world_loc = comp_transform.transform_location(local_loc)
                control_points.append({
                    "world_loc": world_loc,
                    "half_width": half_width,
                })
            except Exception as e:
                unreal.log_warning(f"Erro ao ler {cp_name}: {e}")

    return control_points


def split_and_order_chains(control_points, max_gap_cm=25000.0):
    """
    Agrupa os Control Points em rotas contínuas (componentes conexos separados por > max_gap_cm)
    e ordena cada rota topologicamente pelo vizinho mais próximo (Nearest-Neighbor),
    garantindo que não haja saltos ou laços mesmo após estender/editar Control Points no editor.
    """
    if not control_points:
        return []

    # 1. Agrupar em componentes conexos (clusters) via BFS
    unvisited = list(range(len(control_points)))
    clusters = []

    while unvisited:
        seed = unvisited.pop(0)
        comp = [seed]
        queue = [seed]
        while queue:
            curr = queue.pop(0)
            still_unvisited = []
            for cand in unvisited:
                if dist_3d(control_points[curr], control_points[cand]) <= max_gap_cm:
                    comp.append(cand)
                    queue.append(cand)
                else:
                    still_unvisited.append(cand)
            unvisited = still_unvisited

        if len(comp) >= 2:
            clusters.append([control_points[idx] for idx in comp])

    # 2. Para cada cluster, construir a cadeia ordenada (estendendo pelas duas pontas)
    ordered_chains = []
    for pts in clusters:
        remaining = list(pts)
        # Começa pelo primeiro ponto e cresce sempre pelo vizinho mais próximo em qualquer uma das duas pontas
        chain = [remaining.pop(0)]
        while remaining:
            best_idx = -1
            best_dist = float("inf")
            insert_at_start = False

            for idx, cand in enumerate(remaining):
                d_end = dist_3d(chain[-1], cand)
                if d_end < best_dist:
                    best_dist = d_end
                    best_idx = idx
                    insert_at_start = False

                d_start = dist_3d(chain[0], cand)
                if d_start < best_dist:
                    best_dist = d_start
                    best_idx = idx
                    insert_at_start = True

            chosen = remaining.pop(best_idx)
            if insert_at_start:
                chain.insert(0, chosen)
            else:
                chain.append(chosen)

        ordered_chains.append(chain)

    return ordered_chains


def identify_route(chain):
    """
    Identifica a rota geograficamente pela coordenada Y média, independente da ordem
    dos IDs dos Control Points:
      - Cianita <-> Usina: região Sul do mapa (Y < -200000)
      - Britador <-> Sapecado: região Norte/Central (Y >= -200000)
    """
    avg_y = sum(pt["world_loc"].y for pt in chain) / len(chain)
    p0 = chain[0]["world_loc"]
    p_end = chain[-1]["world_loc"]

    if avg_y < -200000.0:
        # Cianita (cota mais baixa ~-113m) <-> Usina (cota mais alta ~-40m)
        route = ROUTE_CIANITA
        pt0_is_descarga = p0.z < p_end.z
    else:
        # Britador (Z ~-56m) <-> Sapecado (Z ~-135m)
        route = ROUTE_SAPECADO
        pt0_is_descarga = p0.z > p_end.z

    # O carregado vai sempre da Carga para a Descarga: se [00] é a Descarga, vai de fim -> 0 (-1);
    # caso contrário, vai de 0 -> fim (+1)
    if pt0_is_descarga:
        (name_pt0, zone_pt0), (name_ptEnd, zone_ptEnd) = route["descarga"], route["carga"]
    else:
        (name_pt0, zone_pt0), (name_ptEnd, zone_ptEnd) = route["carga"], route["descarga"]

    return {
        "tag": route["tag"],
        "is_slip": route["is_slip"],
        "loaded_exit_is_descent": route["loaded_exit_is_descent"],
        "loaded_dir": -1 if pt0_is_descarga else +1,
        "name_pt0": name_pt0,
        "name_ptEnd": name_ptEnd,
        "zone_pt0": zone_pt0,
        "zone_ptEnd": zone_ptEnd,
    }


def project_to_ground(world, x, y, ref_z, trace_up=2500.0, trace_down=2500.0):
    """
    Faz um Line Trace vertical para encontrar a cota exata Z do terreno (Landscape).
    """
    start = unreal.Vector(x, y, ref_z + trace_up)
    end = unreal.Vector(x, y, ref_z - trace_down)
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
                    return out_hit.impact_point.z
            elif hasattr(hit, "impact_point") and hit.impact_point.z != 0.0:
                return hit.impact_point.z
    except Exception:
        pass
    return ref_z


def sample_chain_at_distance(chain, target_dist_cm):
    cum_d = 0.0
    for i in range(len(chain) - 1):
        p0 = chain[i]["world_loc"]
        p1 = chain[i + 1]["world_loc"]
        seg_len = dist_vec(p0, p1)
        if seg_len < 1e-3:
            continue

        if cum_d + seg_len >= target_dist_cm or i == len(chain) - 2:
            alpha = max(0.0, min(1.0, (target_dist_cm - cum_d) / seg_len))
            x = p0.x + (p1.x - p0.x) * alpha
            y = p0.y + (p1.y - p0.y) * alpha
            z = p0.z + (p1.z - p0.z) * alpha

            dx = p1.x - p0.x
            dy = p1.y - p0.y
            mag2d = math.hypot(dx, dy)
            fx, fy = (dx / mag2d, dy / mag2d) if mag2d > 1e-4 else (1.0, 0.0)

            hw0 = chain[i]["half_width"]
            hw1 = chain[i + 1]["half_width"]
            hw = hw0 + (hw1 - hw0) * alpha

            return unreal.Vector(x, y, z), (fx, fy), hw

        cum_d += seg_len

    p_last = chain[-1]["world_loc"]
    return p_last, (1.0, 0.0), chain[-1]["half_width"]


def compute_chain_metrics(chain):
    cum_dists = [0.0]
    seg_grades = []
    for i in range(len(chain) - 1):
        p0 = chain[i]["world_loc"]
        p1 = chain[i + 1]["world_loc"]
        d3 = dist_vec(p0, p1)
        d2 = max(1.0, math.hypot(p1.x - p0.x, p1.y - p0.y))
        dz = p1.z - p0.z
        cum_dists.append(cum_dists[-1] + d3)
        seg_grades.append((dz / d2) * 100.0)
    return cum_dists, seg_grades


# ==============================================================================
# ETAPA 1: PONTALETES
# ==============================================================================

def find_pontalete_template(all_actors):
    """
    Descobre a classe do Pontalete_BP e copia a aparência (PlacedMesh/Color1..3) de um
    pontalete colocado manualmente no nível, se houver. Sem nenhum pontalete no nível,
    carrega a classe direto do asset.
    """
    bp_class = None
    template_props = {}
    for actor in all_actors:
        if "Pontalete" in actor.get_class().get_name() or "Pontalete" in actor.get_actor_label():
            if bp_class is None:
                bp_class = actor.get_class()
            if not actor.get_actor_label().startswith(PONTALETE_AUTO_PREFIX):
                for p_name in PONTALETE_TEMPLATE_PROPS:
                    try:
                        val = actor.get_editor_property(p_name)
                        if val is not None:
                            template_props[p_name] = val
                    except Exception:
                        pass

    if bp_class is None:
        bp_class = load_blueprint_class("/Game/Sirv/Static/props/Pontaletes/Pontalete_BP")

    return bp_class, template_props


def build_pontaletes_for_chain(
    actor_subsystem,
    bp_class,
    template_props,
    chain,
    route_info,
    road_margin_offset=0.0,
    pontalete_spacing_offset=1500.0,
):
    start_loc = chain[0]["world_loc"]
    new_actor = actor_subsystem.spawn_actor_from_class(bp_class, start_loc, unreal.Rotator(0, 0, 0))
    label = f"{PONTALETE_AUTO_PREFIX}_{route_info['tag']}"
    new_actor.set_actor_label(label)

    if route_info["is_slip"]:
        try_set_tags(new_actor, ["SlipZone", "SlipZone_Road"])

    for p_name, p_val in template_props.items():
        try_set_property(new_actor, [p_name], p_val)

    try_set_property(new_actor, ["RoadWidthOffset", "road_width_offset"], float(road_margin_offset))
    try_set_property(new_actor, ["Offset", "offset"], float(pontalete_spacing_offset))

    spline_comp = new_actor.get_component_by_class(unreal.SplineComponent)
    if not spline_comp:
        return 0

    spline_comp.clear_spline_points(False)
    for pt_idx, pt_data in enumerate(chain):
        loc = pt_data["world_loc"]
        shifted_loc = unreal.Vector(loc.x, loc.y, loc.z + PONTALETE_Z_OFFSET_CM)
        spline_comp.add_spline_point(shifted_loc, unreal.SplineCoordinateSpace.WORLD, False)
        spline_comp.set_spline_point_type(pt_idx, unreal.SplinePointType.CURVE, False)
        spline_comp.set_scale_at_spline_point(pt_idx, unreal.Vector(1.0, pt_data["half_width"], 1.0), False)

    spline_comp.update_spline()
    try:
        spline_comp.set_editor_properties({
            "spline_has_been_edited": True,
            "input_spline_points_to_construction_script": True,
        })
    except Exception:
        pass

    live_ism = new_actor.get_component_by_class(unreal.InstancedStaticMeshComponent)
    n_inst = live_ism.get_instance_count() if live_ism else 0
    print(f"  [Pontaletes] '{label}': {len(chain)} pts | {n_inst} pontaletes | Slip={route_info['is_slip']}")
    return n_inst


# ==============================================================================
# ETAPA 2: ZONAS NAS EXTREMIDADES (BP_SpeedZone: 2 Slip + 2 Padrão)
# ==============================================================================

def make_oriented_box_points(anchor_loc, dir_from, dir_to, back_cm, front_cm, half_width_cm, z_offset_cm=40.0):
    dx = dir_to.x - dir_from.x
    dy = dir_to.y - dir_from.y
    mag = math.hypot(dx, dy)
    fx, fy = (dx / mag, dy / mag) if mag >= 1e-3 else (1.0, 0.0)
    rx, ry = -fy, fx
    z = anchor_loc.z + z_offset_cm

    def corner(along_cm, across_cm):
        return unreal.Vector(
            anchor_loc.x + fx * along_cm + rx * across_cm,
            anchor_loc.y + fy * along_cm + ry * across_cm,
            z,
        )

    return [
        corner(-back_cm, -half_width_cm),
        corner(front_cm, -half_width_cm),
        corner(front_cm, half_width_cm),
        corner(-back_cm, half_width_cm),
    ]


def spawn_end_zone(
    actor_subsystem,
    bp_class,
    label,
    center_loc,
    corner_points,
    tags,
    speed_limit,
    load_mode="loaded,unloaded",
):
    zone_actor = actor_subsystem.spawn_actor_from_class(bp_class, center_loc, unreal.Rotator(0, 0, 0))
    zone_actor.set_actor_label(label)

    try_set_tags(zone_actor, tags)
    try_set_property(zone_actor, ["ZoneCode", "zone_code"], label)
    try_set_property(zone_actor, ["SpeedLimit", "speed_limit"], float(speed_limit))
    try_set_property(zone_actor, ["LoadMode", "load_mode"], str(load_mode))

    spline_comp = zone_actor.get_component_by_class(unreal.SplineComponent)
    if spline_comp:
        spline_comp.clear_spline_points(False)
        for idx, pt in enumerate(corner_points):
            spline_comp.add_spline_point(pt, unreal.SplineCoordinateSpace.WORLD, False)
            spline_comp.set_spline_point_type(idx, unreal.SplinePointType.LINEAR, False)
        spline_comp.set_closed_loop(True, False)
        spline_comp.update_spline()
        try:
            spline_comp.set_editor_properties({
                "spline_has_been_edited": True,
                "input_spline_points_to_construction_script": True,
            })
        except Exception:
            pass

    print(f"  [Zona] '{label}': SpeedLimit={speed_limit} km/h | Tags={tags}")


def build_zones_for_chain(actor_subsystem, zone_class, chain, route_info, preserved_zones, speed_limit):
    """
    Cria as duas zonas das extremidades da rota (as que estiverem em preserved_zones são puladas).
    Retorna quantas zonas foram criadas.
    """
    tags = ["SlipZone", "SlipZone_Area"] if route_info["is_slip"] else []
    created = 0

    if route_info["zone_pt0"] not in preserved_zones:
        p0, p1 = chain[0]["world_loc"], chain[1]["world_loc"]
        corners_0 = make_oriented_box_points(p0, p0, p1, back_cm=6000.0, front_cm=2000.0, half_width_cm=4000.0)
        spawn_end_zone(actor_subsystem, zone_class, route_info["zone_pt0"], p0, corners_0, tags, speed_limit)
        created += 1

    if route_info["zone_ptEnd"] not in preserved_zones:
        p_prev, p_end = chain[-2]["world_loc"], chain[-1]["world_loc"]
        hw_end = 3500.0 if route_info["is_slip"] else 4000.0
        corners_end = make_oriented_box_points(p_end, p_prev, p_end, back_cm=2000.0, front_cm=4500.0, half_width_cm=hw_end)
        spawn_end_zone(actor_subsystem, zone_class, route_info["zone_ptEnd"], p_end, corners_end, tags, speed_limit)
        created += 1

    return created


# ==============================================================================
# ETAPA 3: PLACAS DE VELOCIDADE (placa_20 e placa_50)
# ==============================================================================

def spawn_sign_at_chain_distance(
    actor_subsystem,
    world,
    chain,
    dist_along_chain_cm,
    travel_direction,
    mesh_asset,
    sign_label,
):
    center_pos, (fx, fy), half_width = sample_chain_at_distance(chain, dist_along_chain_cm)
    vx = fx * travel_direction
    vy = fy * travel_direction
    rx = -vy
    ry = vx

    lateral_dist = half_width + SIGN_OUTSIDE_OFFSET_CM
    sign_x = center_pos.x + rx * lateral_dist
    sign_y = center_pos.y + ry * lateral_dist
    sign_z = project_to_ground(world, sign_x, sign_y, center_pos.z)

    # unreal.Rotator(a, b, c) usa a ordem (Roll, Pitch, Yaw): atribuir pelos nomes evita deitar a placa
    yaw_deg = math.degrees(math.atan2(-vy, -vx))
    sign_rot = unreal.Rotator()
    sign_rot.roll = 0.0
    sign_rot.pitch = 0.0
    sign_rot.yaw = float(yaw_deg)

    sign_loc = unreal.Vector(sign_x, sign_y, sign_z)
    sign_actor = actor_subsystem.spawn_actor_from_class(unreal.StaticMeshActor, sign_loc, sign_rot)
    sign_actor.set_actor_scale3d(unreal.Vector(SIGN_SCALE, SIGN_SCALE, SIGN_SCALE))
    sign_actor.set_actor_label(sign_label)

    try:
        sign_actor.set_folder_path(SIGN_FOLDER)
    except Exception:
        pass
    try_set_tags(sign_actor, [SIGN_TAG])

    sm_comp = sign_actor.get_component_by_class(unreal.StaticMeshComponent)
    if sm_comp:
        sm_comp.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        sm_comp.set_static_mesh(mesh_asset)
        sm_comp.set_editor_property("mobility", unreal.ComponentMobility.STATIC)


def build_signs_for_chain(
    actor_subsystem,
    world,
    chain,
    route_info,
    mesh_20,
    mesh_50,
    plaza_entry_advance_cm=3000.0,
    plaza_exit_offset_cm=3000.0,
    downhill_grade_threshold=-3.5,
    min_downhill_length_cm=8000.0,
    repeat_50_every_cm=50000.0,
):
    cum_dists, seg_grades = compute_chain_metrics(chain)
    total_len = cum_dists[-1]
    route_tag = route_info["tag"]
    loaded_dir = route_info["loaded_dir"]
    name_pt0 = route_info["name_pt0"]
    name_ptEnd = route_info["name_ptEnd"]
    spawned = 0

    def place(dist_cm, direction, mesh, name):
        nonlocal spawned
        spawn_sign_at_chain_distance(
            actor_subsystem, world, chain, dist_cm, direction, mesh, f"PlacaVel_{route_tag}_{name}"
        )
        spawned += 1

    def exit_of(direction):
        """Distância (ao longo da rota) e nome da extremidade de onde parte quem trafega no sentido informado."""
        if direction == +1:
            return plaza_exit_offset_cm, name_pt0
        return total_len - plaza_exit_offset_cm, name_ptEnd

    # 1. Entradas nas extremidades (20 km/h)
    place(max(1000.0, total_len - plaza_entry_advance_cm), +1, mesh_20, f"20kmh_Entrada_{name_ptEnd}")
    place(min(total_len - 1000.0, plaza_entry_advance_cm), -1, mesh_20, f"20kmh_Entrada_{name_pt0}")

    # 2. Sentido Vazio (50 km/h)
    empty_dir = -loaded_dir
    d_exit_unloaded, name_unloaded_origin = exit_of(empty_dir)
    place(d_exit_unloaded, empty_dir, mesh_50, f"50kmh_SaidaVazio_{name_unloaded_origin}")

    curr_d = d_exit_unloaded + repeat_50_every_cm * empty_dir
    while 12000.0 < curr_d < (total_len - 12000.0):
        place(curr_d, empty_dir, mesh_50, f"50kmh_Vazio_{int(curr_d/100)}m")
        curr_d += (repeat_50_every_cm * empty_dir)

    # 3. Sentido Carregado (50 km/h em plano/subida e 20 km/h em descida carregado)
    d_exit_loaded, name_loaded_origin = exit_of(loaded_dir)
    seg_indices = list(range(len(chain) - 1)) if loaded_dir == +1 else list(range(len(chain) - 2, -1, -1))

    def run_length(from_pos, keep_going):
        """Soma o comprimento dos segmentos seguintes (no sentido carregado) enquanto keep_going(grade) for verdadeiro."""
        length = 0.0
        for look_ahead in seg_indices[from_pos:]:
            if not keep_going(seg_grades[look_ahead] * loaded_dir):
                break
            length += (cum_dists[look_ahead + 1] - cum_dists[look_ahead])
        return length

    first_grade_loaded = seg_grades[seg_indices[0]] * loaded_dir
    last_sign_dist_loaded = d_exit_loaded

    if first_grade_loaded <= downhill_grade_threshold or route_info["loaded_exit_is_descent"]:
        place(d_exit_loaded, loaded_dir, mesh_20, f"20kmh_SaidaCarregadoEmDescida_{name_loaded_origin}")
        in_downhill = True
    else:
        place(d_exit_loaded, loaded_dir, mesh_50, f"50kmh_SaidaCarregado_{name_loaded_origin}")
        in_downhill = False

    margin_cm = 8000.0
    for idx_pos, seg_i in enumerate(seg_indices):
        grade_loaded = seg_grades[seg_i] * loaded_dir
        seg_enter_dist = cum_dists[seg_i] if loaded_dir == +1 else cum_dists[seg_i + 1]

        if seg_enter_dist < margin_cm or seg_enter_dist > (total_len - margin_cm):
            continue

        dist_to_dest = (total_len - seg_enter_dist) if loaded_dir == +1 else seg_enter_dist

        if not in_downhill and grade_loaded <= downhill_grade_threshold:
            downhill_len = run_length(idx_pos, lambda g: g <= downhill_grade_threshold + 1.5)
            if downhill_len >= min_downhill_length_cm:
                in_downhill = True
                place(seg_enter_dist, loaded_dir, mesh_20, f"20kmh_TopoDescidaCarregado_Pt{seg_i:02d}")
                last_sign_dist_loaded = seg_enter_dist

        elif in_downhill and grade_loaded > -1.0:
            flat_len = run_length(idx_pos, lambda g: g > -2.0)
            if flat_len >= 25000.0 and dist_to_dest > 15000.0:
                in_downhill = False
                place(seg_enter_dist, loaded_dir, mesh_50, f"50kmh_FimDescida_Pt{seg_i:02d}")
                last_sign_dist_loaded = seg_enter_dist

        if abs(seg_enter_dist - last_sign_dist_loaded) >= repeat_50_every_cm and dist_to_dest > 15000.0:
            if in_downhill:
                place(seg_enter_dist, loaded_dir, mesh_20, f"20kmh_ReforcoDescida_{int(seg_enter_dist/100)}m")
            else:
                place(seg_enter_dist, loaded_dir, mesh_50, f"50kmh_ReforcoCarregado_{int(seg_enter_dist/100)}m")
            last_sign_dist_loaded = seg_enter_dist

    print(f"  [Placas] '{route_tag}': {spawned} placas posicionadas.")
    return spawned


# ==============================================================================
# ORQUESTRADOR PRINCIPAL
# ==============================================================================

def sync_mina_pico(
    # Controla apenas as 4 zonas BP_SpeedZone das extremidades (pontaletes e placas são sempre recriados):
    #   True  -> apaga e recria as 4 zonas a cada execução;
    #   False -> preserva as zonas que já existem no nível (ex.: polígonos ajustados manualmente)
    #            e só cria as que estiverem faltando.
    overwrite_zones=False,
    zone_speed_limit=20.0,
):
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    unreal_editor_subsystem = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
    world = unreal_editor_subsystem.get_editor_world()
    all_actors = actor_subsystem.get_all_level_actors()

    # 1. Localizar Landscape Spline
    splines_comp = None
    for actor in all_actors:
        comps = actor.get_components_by_class(unreal.LandscapeSplinesComponent)
        if comps:
            splines_comp = comps[0]
            break
    if not splines_comp:
        unreal.log_error("Nenhuma Landscape Spline encontrada no nível atual!")
        return

    cps = get_all_landscape_control_points(splines_comp)
    chains = split_and_order_chains(cps)
    if not chains:
        unreal.log_warning("Nenhuma cadeia de pontos encontrada.")
        return

    # 2. Carregar Assets (Pontalete_BP, BP_SpeedZone, placa_20, placa_50)
    pontalete_bp_class, template_props = find_pontalete_template(all_actors)
    speed_zone_class = load_blueprint_class("/Game/Blueprints/BP_SpeedZone")
    mesh_20 = unreal.EditorAssetLibrary.load_asset("/Game/Sirv/Static/props/Placas/placa_20")
    mesh_50 = unreal.EditorAssetLibrary.load_asset("/Game/Sirv/Static/props/Placas/placa_50")

    # 3. Limpar atores automáticos antigos (Pontaletes, Placas e Zonas se overwrite_zones=True)
    preserved_zones = set()
    for actor in all_actors:
        label = actor.get_actor_label()
        if label.startswith(PONTALETE_AUTO_PREFIX):
            actor_subsystem.destroy_actor(actor)
        elif label.startswith("PlacaVel_R") or (unreal.Name(SIGN_TAG) in getattr(actor, "tags", [])):
            actor_subsystem.destroy_actor(actor)
        elif label in ZONE_LABELS:
            if overwrite_zones:
                actor_subsystem.destroy_actor(actor)
            else:
                preserved_zones.add(label)

    print(f"\n{SEPARATOR}")
    print(f" SYNC MINA DO PICO: {len(cps)} Control Points -> {len(chains)} Rotas")
    print(SEPARATOR)

    total_pontaletes = 0
    total_zones = 0
    total_signs = 0

    for chain in chains:
        route_info = identify_route(chain)
        print(f"\n--- {route_info['tag']} ({len(chain)} pontos | Slip={route_info['is_slip']}) ---")

        # A. Pontaletes
        if pontalete_bp_class:
            total_pontaletes += build_pontaletes_for_chain(
                actor_subsystem, pontalete_bp_class, template_props, chain, route_info
            )

        # B. Zonas nas 2 extremidades
        if speed_zone_class:
            total_zones += build_zones_for_chain(
                actor_subsystem, speed_zone_class, chain, route_info, preserved_zones, zone_speed_limit
            )

        # C. Placas de Velocidade
        if mesh_20 and mesh_50:
            total_signs += build_signs_for_chain(
                actor_subsystem, world, chain, route_info, mesh_20, mesh_50
            )

    print(f"\n{SEPARATOR}")
    print(
        f" CONCLUÍDO: {total_pontaletes} pontaletes | {total_zones} zonas criadas "
        f"({len(preserved_zones)} preservadas) | {total_signs} placas!"
    )
    print(SEPARATOR)


if __name__ == "__main__":
    sync_mina_pico()
