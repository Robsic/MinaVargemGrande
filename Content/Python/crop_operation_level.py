"""
Auxilia na atualização dos níveis operacionais recortados (MVG_OP1_SAPECADO e MVG_OP2_CIANITA)
a partir de uma cópia do nível mestre MVG_SIMULATION_2026.

IMPORTANTE (Limitação da API Python da UE5):
  - Se o terreno usar LandscapeStreamingProxy (World Partition), este script remove
    automaticamente os proxies fora da grade (cx, cy) da operação.
  - Se o terreno for um único ator ALandscape, a UE5 não expõe ULandscapeInfo::DeleteComponents
    para Python (chamar destroy_component() direto corrompe colisão/mapa interno do Landscape).
    Nesse caso, o script:
      1. Remove automaticamente os atores da outra rota (pontaletes, zonas e placas);
      2. Desenha a moldura exata da grade de componentes a manter (via spline guia temporária
         'CropGuide_<OP>') para você apagar o que estiver fora em Landscape Mode -> Manage -> Delete;
      3. Lista (ou remove, se solicitado) atores da outra operação fora da área de recorte
         (ex.: britador, máquinas de carregamento, vegetação), protegendo atores globais.

Uso no console Python da UE5 (após abrir a cópia salva de S_MVG_OP1_SAPECADO_ ou S_MVG_OP2_CIANITA):
    import crop_operation_level as col
    col.prepare_operation("OP1_SAPECADO")        # ou "OP2_CIANITA"
    # (Se houver atores fora da moldura listados e quiser removê-los:)
    col.remove_outside_actors("OP1_SAPECADO")    # ou "OP2_CIANITA"
    # (Se for ALandscape único, apague os componentes fora da moldura em Landscape -> Manage -> Delete)
    col.clear_crop_guides()                      # remove a moldura guia temporária
"""

import unreal

COMP_QUADS = 510
LANDSCAPE_SCALE_XY = 100.0
COMP_SIZE_CM = COMP_QUADS * LANDSCAPE_SCALE_XY  # 51000.0 cm = 510 m

OPERATIONS = {
    "OP1_SAPECADO": {
        "cx_min": 2,
        "cx_max": 8,
        "cy_min": 7,
        "cy_max": 12,
        "remove_prefixes": (
            "Pontalete_Auto_R02_Cianita",
            "SlipZone_Descarga_Cianita",
            "SlipZone_Carga_Rejeito",
            "PlacaVel_R02_Cianita",
        ),
    },
    "OP2_CIANITA": {
        "cx_min": 3,
        "cx_max": 7,
        "cy_min": 0,
        "cy_max": 4,
        "remove_prefixes": (
            "Pontalete_Auto_R01_Sapecado",
            "SpeedZone_Britador_Descarga",
            "SpeedZone_Sapecado_Carga",
            "PlacaVel_R01_Sapecado",
        ),
    },
}

GUIDE_PREFIX = "CropGuide_"

PROTECTED_CLASS_NAMES = frozenset({
    "WorldSettings",
    "Landscape",
    "LandscapeStreamingProxy",
    "LandscapeGizmoActiveActor",
    "LandscapeSplineActor",
    "DirectionalLight",
    "SkyLight",
    "SkyAtmosphere",
    "ExponentialHeightFog",
    "VolumetricCloud",
    "AtmosphericFog",
    "PostProcessVolume",
    "LightmassImportanceVolume",
    "SphereReflectionCapture",
    "BoxReflectionCapture",
    "PlanarReflection",
    "Brush",
    "DefaultPhysicsVolume",
    "BlockingVolume",
    "KillZVolume",
    "PhysicsVolume",
    "AudioVolume",
    "CameraBlockingVolume",
    "PlayerStart",
    "CameraActor",
    "CineCameraActor",
    "LevelSequenceActor",
    "AbstractNavData",
    "RecastNavMesh",
    "NavMeshBoundsVolume",
    "GameMode",
    "GameState",
    "GameNetworkManager",
    "GameSession",
    "HUD",
    "PlayerController",
    "Spectator",
})

PROTECTED_CLASS_PREFIXES = (
    "Sirv",
    "Weather",
    "BP_Sky",
    "SkySphere",
    "Ultra_Dynamic",
    "DisplayCluster",
)


def _validate_op_key(op_key: str) -> dict:
    """Valida a chave da operação e retorna sua configuração."""
    if op_key not in OPERATIONS:
        raise ValueError(f"Operação inválida: {op_key}. Use uma de: {list(OPERATIONS.keys())}")
    return OPERATIONS[op_key]


def _find_landscape_actors(all_actors: list) -> tuple:
    """Separa proxies (World Partition) e atores ALandscape principais do nível."""
    proxies = [a for a in all_actors if a.get_class().get_name() == "LandscapeStreamingProxy"]
    main_landscapes = [a for a in all_actors if a.get_class().get_name() == "Landscape"]
    return main_landscapes, proxies


def _get_crop_bounds_world(ref_landscape, cfg: dict) -> tuple:
    """Calcula os limites mundiais (cm) (x_min, x_max, y_min, y_max, ref_z) da área a manter."""
    loc = ref_landscape.get_actor_location()
    origin_x, origin_y, ref_z = float(loc.x), float(loc.y), float(loc.z)
    x_min = origin_x + cfg["cx_min"] * COMP_SIZE_CM
    x_max = origin_x + (cfg["cx_max"] + 1) * COMP_SIZE_CM
    y_min = origin_y + cfg["cy_min"] * COMP_SIZE_CM
    y_max = origin_y + (cfg["cy_max"] + 1) * COMP_SIZE_CM
    return x_min, x_max, y_min, y_max, ref_z


def _is_protected_actor(actor) -> bool:
    """Retorna True se o ator for global/sistema ou uma guia temporária."""
    label = actor.get_actor_label()
    if label.startswith(GUIDE_PREFIX):
        return True
    class_name = actor.get_class().get_name()
    if class_name in PROTECTED_CLASS_NAMES:
        return True
    return class_name.startswith(PROTECTED_CLASS_PREFIXES)


def _get_actor_2d_bounds(actor) -> tuple:
    """Retorna (min_x, max_x, min_y, max_y, origin_x, origin_y) com fallback para ActorLocation."""
    try:
        origin, extent = actor.get_actor_bounds(False)
        ox, oy = float(origin.x), float(origin.y)
        ex, ey, ez = abs(float(extent.x)), abs(float(extent.y)), abs(float(extent.z))
        if ex == 0.0 and ey == 0.0 and ez == 0.0:
            loc = actor.get_actor_location()
            ox, oy = float(loc.x), float(loc.y)
    except Exception:
        loc = actor.get_actor_location()
        ox, oy = float(loc.x), float(loc.y)
        ex, ey = 0.0, 0.0
    return ox - ex, ox + ex, oy - ey, oy + ey, ox, oy


def clear_crop_guides():
    """Remove molduras guia temporárias criadas por prepare_operation()."""
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    for actor in list(actor_subsystem.get_all_level_actors()):
        if actor.get_actor_label().startswith(GUIDE_PREFIX):
            actor_subsystem.destroy_actor(actor)
            removed += 1
    print(f"[CropOp] {removed} guia(s) temporário(s) removido(s).")


def _spawn_crop_guide_box(actor_subsystem, op_key: str, ref_landscape, cfg: dict):
    """Cria uma spline fechada retangular demarcando exatamente os componentes a manter."""
    x_min, x_max, y_min, y_max, ref_z = _get_crop_bounds_world(ref_landscape, cfg)
    z_guide = ref_z + 5000.0  # 50 m acima do nível de referência para fácil visualização de topo

    corners = [
        unreal.Vector(x_min, y_min, z_guide),
        unreal.Vector(x_max, y_min, z_guide),
        unreal.Vector(x_max, y_max, z_guide),
        unreal.Vector(x_min, y_max, z_guide),
    ]

    bp_asset = unreal.EditorAssetLibrary.load_asset("/Game/Blueprints/BP_SpeedZone")
    bp_class = bp_asset.generated_class() if bp_asset else None
    if bp_class is None:
        print("[CropOp] Aviso: BP_SpeedZone não encontrado para desenhar moldura guia.")
        print(f"         Limites a manter (cm): X=[{x_min:.0f}, {x_max:.0f}], Y=[{y_min:.0f}, {y_max:.0f}]")
        return

    center = unreal.Vector((x_min + x_max) * 0.5, (y_min + y_max) * 0.5, z_guide)
    guide = actor_subsystem.spawn_actor_from_class(bp_class, center, unreal.Rotator(0, 0, 0))
    guide.set_actor_label(f"{GUIDE_PREFIX}{op_key}")

    spline_comp = guide.get_component_by_class(unreal.SplineComponent)
    if spline_comp:
        spline_comp.clear_spline_points(False)
        for idx, pt in enumerate(corners):
            spline_comp.add_spline_point(pt, unreal.SplineCoordinateSpace.WORLD, False)
            spline_comp.set_spline_point_type(idx, unreal.SplinePointType.LINEAR, False)
        spline_comp.set_closed_loop(True, False)
        spline_comp.update_spline()

    print(
        f"[CropOp] Moldura guia '{GUIDE_PREFIX}{op_key}' criada: "
        f"X=[{x_min/100:.0f}m, {x_max/100:.0f}m], Y=[{y_min/100:.0f}m, {y_max/100:.0f}m]"
    )


def list_outside_actors(op_key: str, margin_m: float = 150.0) -> list:
    """Lista atores não protegidos cujo bounding box 2D está fora da área da operação."""
    cfg = _validate_op_key(op_key)
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    all_actors = list(actor_subsystem.get_all_level_actors())
    main_landscapes, proxies = _find_landscape_actors(all_actors)
    if not main_landscapes and not proxies:
        unreal.log_error("[CropOp] Nenhum Landscape encontrado no nível atual!")
        return []

    ref_landscape = main_landscapes[0] if main_landscapes else proxies[0]
    x_min, x_max, y_min, y_max, _ = _get_crop_bounds_world(ref_landscape, cfg)
    margin_cm = float(margin_m) * 100.0
    keep_x_min, keep_x_max = x_min - margin_cm, x_max + margin_cm
    keep_y_min, keep_y_max = y_min - margin_cm, y_max + margin_cm

    outside = []
    for actor in all_actors:
        if _is_protected_actor(actor):
            continue
        a_min_x, a_max_x, a_min_y, a_max_y, ox, oy = _get_actor_2d_bounds(actor)
        overlaps_x = (a_max_x >= keep_x_min) and (a_min_x <= keep_x_max)
        overlaps_y = (a_max_y >= keep_y_min) and (a_min_y <= keep_y_max)
        if not (overlaps_x and overlaps_y):
            outside.append((actor, actor.get_actor_label(), actor.get_class().get_name(), ox / 100.0, oy / 100.0))

    print(
        f"[CropOp] Atores fora da área de {op_key} (margem={margin_m:.0f}m, "
        f"X=[{keep_x_min/100:.0f}m..{keep_x_max/100:.0f}m], "
        f"Y=[{keep_y_min/100:.0f}m..{keep_y_max/100:.0f}m]): {len(outside)}"
    )
    for idx, (_actor, label, class_name, ox_m, oy_m) in enumerate(outside, start=1):
        print(f"  {idx:3d}. {label} [{class_name}] @ ({ox_m:.1f}m, {oy_m:.1f}m)")

    return [item[0] for item in outside]


def remove_outside_actors(op_key: str, margin_m: float = 150.0, include_foliage: bool = True) -> int:
    """Remove atores fora da área da operação (protegendo classes globais e opcionalmente foliage)."""
    outside_actors = list_outside_actors(op_key, margin_m=margin_m)
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    skipped_foliage = 0
    for actor in outside_actors:
        if not include_foliage and actor.get_class().get_name() == "InstancedFoliageActor":
            skipped_foliage += 1
            continue
        actor_subsystem.destroy_actor(actor)
        removed += 1

    extra = f" ({skipped_foliage} InstancedFoliageActor preservado(s))" if skipped_foliage else ""
    print(f"[CropOp] {removed} ator(es) fora da área de {op_key} removido(s){extra}.")
    return removed


def prepare_operation(
    op_key: str,
    remove_other_route_actors: bool = True,
    remove_outside: bool = False,
    margin_m: float = 150.0,
):
    """
    Prepara o nível atualmente aberto para a operação informada ('OP1_SAPECADO' ou 'OP2_CIANITA').
    """
    cfg = _validate_op_key(op_key)
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    all_actors = list(actor_subsystem.get_all_level_actors())

    # 1. Remover atores da outra rota (pontaletes, zonas e placas)
    removed_actors = 0
    if remove_other_route_actors:
        for actor in all_actors:
            label = actor.get_actor_label()
            if label.startswith(cfg["remove_prefixes"]):
                actor_subsystem.destroy_actor(actor)
                removed_actors += 1
        print(f"[CropOp] {removed_actors} ator(es) da outra rota removidos.")

    # 2. Analisar Landscape / LandscapeStreamingProxy
    all_actors = list(actor_subsystem.get_all_level_actors())
    main_landscapes, proxies = _find_landscape_actors(all_actors)

    if not main_landscapes and not proxies:
        unreal.log_error("[CropOp] Nenhum Landscape encontrado no nível atual!")
        return

    ref_landscape = main_landscapes[0] if main_landscapes else proxies[0]

    if proxies:
        # World Partition: cada proxy pode ser deletado com segurança via destroy_actor()
        kept_proxies = 0
        deleted_proxies = 0
        for proxy in proxies:
            comps = proxy.get_components_by_class(unreal.LandscapeComponent)
            keep = False
            for c in comps:
                sx = int(c.get_editor_property("section_base_x")) // COMP_QUADS
                sy = int(c.get_editor_property("section_base_y")) // COMP_QUADS
                if cfg["cx_min"] <= sx <= cfg["cx_max"] and cfg["cy_min"] <= sy <= cfg["cy_max"]:
                    keep = True
                    break
            if keep:
                kept_proxies += 1
            else:
                actor_subsystem.destroy_actor(proxy)
                deleted_proxies += 1
        print(f"[CropOp] World Partition detectado: {kept_proxies} proxies mantidos, {deleted_proxies} removidos.")
    else:
        # ALandscape único: contar componentes e criar moldura guia exata para deletar com segurança no editor
        comps = ref_landscape.get_components_by_class(unreal.LandscapeComponent)
        keep_count = 0
        delete_count = 0
        for c in comps:
            sx = int(c.get_editor_property("section_base_x")) // COMP_QUADS
            sy = int(c.get_editor_property("section_base_y")) // COMP_QUADS
            if cfg["cx_min"] <= sx <= cfg["cx_max"] and cfg["cy_min"] <= sy <= cfg["cy_max"]:
                keep_count += 1
            else:
                delete_count += 1

        clear_crop_guides()
        _spawn_crop_guide_box(actor_subsystem, op_key, ref_landscape, cfg)
        print(
            f"[CropOp] ALandscape único detectado ({len(comps)} componentes): "
            f"manter {keep_count} (cx={cfg['cx_min']}..{cfg['cx_max']}, cy={cfg['cy_min']}..{cfg['cy_max']}), "
            f"apagar {delete_count} fora da moldura '{GUIDE_PREFIX}{op_key}' via Landscape Mode -> Manage -> Delete."
        )
        print("[CropOp] Ao terminar de deletar no editor, execute: col.clear_crop_guides()")

    # 3. Verificar ou remover atores fora da área de recorte (ex.: props/máquinas/foliage da outra operação)
    if remove_outside:
        remove_outside_actors(op_key, margin_m=margin_m)
    else:
        outside = list_outside_actors(op_key, margin_m=margin_m)
        if outside:
            print(
                f"[CropOp] DICA: revise a lista acima; para remover esses {len(outside)} ator(es) "
                f"fora da área de {op_key}, execute: col.remove_outside_actors(\"{op_key}\")"
            )
