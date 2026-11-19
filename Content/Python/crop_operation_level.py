"""
Auxilia na atualização dos níveis operacionais recortados (MVG_OP1_SAPECADO e MVG_OP2_CIANITA)
a partir de uma cópia do nível mestre MVG_SIMULATION_2026.

IMPORTANTE (Limitação da API Python da UE5.3):
  - Se o terreno usar LandscapeStreamingProxy (World Partition), este script remove
    automaticamente os proxies fora da grade (cx, cy) da operação.
  - Se o terreno for um único ator ALandscape, a UE5.3 não expõe ULandscapeInfo::DeleteComponents
    para Python (chamar destroy_component() direto corrompe colisão/mapa interno do Landscape).
    Nesse caso, o script:
      1. Remove automaticamente os atores da outra rota (pontaletes, zonas e placas);
      2. Desenha a moldura exata da grade de componentes a manter (via spline guia temporária
         'CropGuide_<OP>') para você apagar o que estiver fora em Landscape Mode -> Manage -> Delete.

Uso no console Python da UE5 (após abrir a cópia salva de MVG_OP1_SAPECADO ou MVG_OP2_CIANITA):
    import crop_operation_level as col
    col.prepare_operation("OP1_SAPECADO")   # ou "OP2_CIANITA"
    # (Se for ALandscape único, apague os componentes fora da moldura em Landscape -> Manage -> Delete)
    col.clear_crop_guides()                 # remove a moldura guia temporária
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


def clear_crop_guides():
    """Remove molduras guia temporárias criadas por prepare_operation()."""
    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = 0
    for actor in list(actor_subsystem.get_all_level_actors()):
        if actor.get_actor_label().startswith(GUIDE_PREFIX):
            actor_subsystem.destroy_actor(actor)
            removed += 1
    print(f"[CropOp] {removed} guia(s) temporário(s) removido(s).")


def _spawn_crop_guide_box(actor_subsystem, op_key, origin_x, origin_y, ref_z, cfg):
    """Cria uma spline fechada retangular demarcando exatamente os componentes a manter."""
    x_min = origin_x + cfg["cx_min"] * COMP_SIZE_CM
    x_max = origin_x + (cfg["cx_max"] + 1) * COMP_SIZE_CM
    y_min = origin_y + cfg["cy_min"] * COMP_SIZE_CM
    y_max = origin_y + (cfg["cy_max"] + 1) * COMP_SIZE_CM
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


def prepare_operation(op_key: str, remove_other_route_actors: bool = True):
    """
    Prepara o nível atualmente aberto para a operação informada ('OP1_SAPECADO' ou 'OP2_CIANITA').
    """
    if op_key not in OPERATIONS:
        raise ValueError(f"Operação inválida: {op_key}. Use uma de: {list(OPERATIONS.keys())}")

    cfg = OPERATIONS[op_key]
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
    proxies = [a for a in all_actors if a.get_class().get_name() == "LandscapeStreamingProxy"]
    main_landscapes = [a for a in all_actors if a.get_class().get_name() == "Landscape"]

    if not main_landscapes and not proxies:
        unreal.log_error("[CropOp] Nenhum Landscape encontrado no nível atual!")
        return

    ref_landscape = main_landscapes[0] if main_landscapes else proxies[0]
    loc = ref_landscape.get_actor_location()
    origin_x, origin_y, ref_z = float(loc.x), float(loc.y), float(loc.z)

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
        _spawn_crop_guide_box(actor_subsystem, op_key, origin_x, origin_y, ref_z, cfg)
        print(
            f"[CropOp] ALandscape único detectado ({len(comps)} componentes): "
            f"manter {keep_count} (cx={cfg['cx_min']}..{cfg['cx_max']}, cy={cfg['cy_min']}..{cfg['cy_max']}), "
            f"apagar {delete_count} fora da moldura '{GUIDE_PREFIX}{op_key}' via Landscape Mode -> Manage -> Delete."
        )
        print("[CropOp] Ao terminar de deletar no editor, execute: col.clear_crop_guides()")
