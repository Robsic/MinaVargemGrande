"""
import_vegetacao_fab.py

Importa automaticamente as 3 espécies de arbustos baixados do Fab (versão Low)
extraídas em /home/iago/Downloads/Vegetacao_Fab/ para:
  /Game/Sirv/Static/props/Vegetacao/<Especie>/

Para cada espécie:
  1. Importa as 5 texturas essenciais (BaseColor, Opacity, Normal, Roughness, Translucency)
     com sRGB / compressão corretas.
  2. Cria e compila o Material PBR Masked + Two Sided Foliage já conectado.
  3. Importa 4 variações leves (VarA..VarD em LOD1.fbx) sem colisão e aplica o Material.

Como executar na Unreal Engine 5:
  Tools -> Execute Python Script -> selecione Content/Python/import_vegetacao_fab.py
  (ou no Console Python: import import_vegetacao_fab; import_vegetacao_fab.run())
"""

import os
import unreal

SOURCE_ROOT = "/home/iago/Downloads/Vegetacao_Fab"
DEST_ROOT = "/Game/Sirv/Static/props/Vegetacao"

SPECIES = [
    {
        "name": "Black_Locust",
        "prefix": "Black_Locust_wdvhberja_Low",
        "code": "wdvhberja",
        "variants": ["VarA", "VarB", "VarC", "VarD"],
    },
    {
        "name": "Elderberry",
        "prefix": "Elderberry_wfzobb2ia_Low",
        "code": "wfzobb2ia",
        "variants": ["VarA", "VarB", "VarC", "VarD"],
    },
    {
        "name": "European_Spindle",
        "prefix": "European_Spindle_wk1ncbxja_Low",
        "code": "wk1ncbxja",
        "variants": ["VarA", "VarB", "VarC", "VarD"],
    },
]

TEXTURE_SPECS = [
    ("BaseColor", True, unreal.TextureCompressionSettings.TC_DEFAULT),
    ("Opacity", False, unreal.TextureCompressionSettings.TC_GRAYSCALE),
    ("Normal", False, unreal.TextureCompressionSettings.TC_NORMALMAP),
    ("Roughness", False, unreal.TextureCompressionSettings.TC_GRAYSCALE),
    ("Translucency", True, unreal.TextureCompressionSettings.TC_DEFAULT),
]


def import_textures(src_dir: str, prefix: str, dest_tex_dir: str) -> dict:
    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    tasks = []
    expected = {}

    for suffix, is_srgb, compression in TEXTURE_SPECS:
        fname = f"{prefix}_1K_{suffix}.jpg"
        fpath = os.path.join(src_dir, fname)
        if not os.path.exists(fpath):
            unreal.log_warning(f"[Vegetacao] Textura não encontrada: {fpath}")
            continue
        asset_name = f"T_{prefix}_{suffix}"
        task = unreal.AssetImportTask()
        task.filename = fpath
        task.destination_path = dest_tex_dir
        task.destination_name = asset_name
        task.replace_existing = True
        task.automated = True
        task.save = True
        tasks.append(task)
        expected[suffix] = (f"{dest_tex_dir}/{asset_name}", is_srgb, compression)

    if tasks:
        asset_tools.import_asset_tasks(tasks)

    loaded = {}
    for suffix, (asset_path, is_srgb, compression) in expected.items():
        tex = unreal.EditorAssetLibrary.load_asset(asset_path)
        if tex:
            changed = False
            if tex.get_editor_property("srgb") != is_srgb:
                tex.set_editor_property("srgb", is_srgb)
                changed = True
            if tex.get_editor_property("compression_settings") != compression:
                tex.set_editor_property("compression_settings", compression)
                changed = True
            if changed:
                unreal.EditorAssetLibrary.save_loaded_asset(tex)
            loaded[suffix] = tex
        else:
            unreal.log_warning(f"[Vegetacao] Falha ao carregar textura importada: {asset_path}")

    return loaded


def build_foliage_material(species_name: str, dest_dir: str, textures: dict):
    mat_name = f"M_{species_name}"
    mat_path = f"{dest_dir}/{mat_name}"

    if unreal.EditorAssetLibrary.does_asset_exist(mat_path):
        mat = unreal.EditorAssetLibrary.load_asset(mat_path)
        return mat

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    mat = asset_tools.create_asset(mat_name, dest_dir, unreal.Material, unreal.MaterialFactoryNew())

    mel = unreal.MaterialEditingLibrary

    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
    mat.set_editor_property("two_sided", True)

    def add_tex_node(key: str, pos_y: int, prop, out_pin: str = "RGB", sampler_type=None):
        tex = textures.get(key)
        if not tex:
            return
        node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -420, pos_y)
        node.texture = tex
        if sampler_type is not None:
            node.sampler_type = sampler_type
        mel.connect_material_property(node, out_pin, prop)

    add_tex_node(
        "BaseColor",
        -320,
        unreal.MaterialProperty.MP_BASE_COLOR,
        "RGB",
        unreal.MaterialSamplerType.SAMPLERTYPE_COLOR,
    )
    add_tex_node(
        "Roughness",
        -80,
        unreal.MaterialProperty.MP_ROUGHNESS,
        "R",
        unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE,
    )
    add_tex_node(
        "Opacity",
        160,
        unreal.MaterialProperty.MP_OPACITY_MASK,
        "R",
        unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE,
    )
    add_tex_node(
        "Normal",
        400,
        unreal.MaterialProperty.MP_NORMAL,
        "RGB",
        unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL,
    )
    add_tex_node(
        "Translucency",
        640,
        unreal.MaterialProperty.MP_SUBSURFACE_COLOR,
        "RGB",
        unreal.MaterialSamplerType.SAMPLERTYPE_COLOR,
    )

    # Evita chamar mel.recompile_material() sincronamente (causa crash GIsRenderingThreadSuspended no Vulkan/Linux)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    return mat


def import_meshes(src_dir: str, sp: dict, dest_mesh_dir: str, mat) -> int:
    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    tasks = []
    imported_paths = []

    for var in sp["variants"]:
        fname = f"{sp['prefix']}_{sp['code']}_{var}_LOD1.fbx"
        fpath = os.path.join(src_dir, fname)
        if not os.path.exists(fpath):
            unreal.log_warning(f"[Vegetacao] FBX não encontrado: {fpath}")
            continue

        asset_name = f"SM_{sp['name']}_{var}"
        options = unreal.FbxImportUI()
        options.import_mesh = True
        options.import_textures = False
        options.import_materials = False
        options.import_as_skeletal = False
        options.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
        options.static_mesh_import_data.combine_meshes = True
        options.static_mesh_import_data.auto_generate_collision = False

        task = unreal.AssetImportTask()
        task.filename = fpath
        task.destination_path = dest_mesh_dir
        task.destination_name = asset_name
        task.replace_existing = True
        task.automated = True
        task.save = True
        task.options = options
        tasks.append(task)
        imported_paths.append(f"{dest_mesh_dir}/{asset_name}")

    if tasks:
        asset_tools.import_asset_tasks(tasks)

    count = 0
    for asset_path in imported_paths:
        mesh = unreal.EditorAssetLibrary.load_asset(asset_path)
        if not mesh:
            unreal.log_warning(f"[Vegetacao] Falha ao carregar malha: {asset_path}")
            continue
        num_slots = len(mesh.static_materials)
        for slot_idx in range(max(1, num_slots)):
            mesh.set_material(slot_idx, mat)
        unreal.EditorAssetLibrary.save_loaded_asset(mesh)
        count += 1

    return count


def run():
    total_meshes = 0
    for sp in SPECIES:
        src_dir = os.path.join(SOURCE_ROOT, sp["name"])
        if not os.path.isdir(src_dir):
            unreal.log_warning(f"[Vegetacao] Pasta de origem ausente: {src_dir}")
            continue

        dest_dir = f"{DEST_ROOT}/{sp['name']}"
        dest_tex_dir = f"{dest_dir}/Textures"
        dest_mesh_dir = f"{dest_dir}/Meshes"

        unreal.log(f"[Vegetacao] === Processando {sp['name']} ===")
        textures = import_textures(src_dir, sp["prefix"], dest_tex_dir)
        mat = build_foliage_material(sp["name"], dest_dir, textures)
        n_meshes = import_meshes(src_dir, sp, dest_mesh_dir, mat)
        total_meshes += n_meshes
        unreal.log(
            f"[Vegetacao] {sp['name']}: {len(textures)} texturas, material {mat.get_name()} e {n_meshes} malhas prontas."
        )

    unreal.log(f"[Vegetacao] CONCLUÍDO! Total de {total_meshes} Static Meshes prontas em {DEST_ROOT}")


if __name__ == "__main__":
    run()
