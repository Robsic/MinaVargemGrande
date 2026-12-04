#!/usr/bin/env bash
set -euo pipefail

# Helper compartilhado por launch_ndisplay_dev.sh e launch_ndisplay_3tvs.sh.
# Requer que CFG_REL_PATH e LOG_NAME sejam definidos antes de chamar launch_sirv_ndisplay.

resolve_ue_editor() {
  if [[ -n "${UE_EDITOR:-}" && -x "${UE_EDITOR}" ]]; then
    printf '%s\n' "${UE_EDITOR}"
    return 0
  fi

  local install_ini="${HOME}/.config/Epic/UnrealEngine/Install.ini"
  if [[ -f "${install_ini}" ]]; then
    local engine_root
    engine_root=$(python3 - "${install_ini}" <<'PY'
import sys
with open(sys.argv[1], "r", encoding="utf-8", errors="ignore") as f:
    for line in f:
        line = line.strip()
        if "=" in line and not line.startswith("["):
            _, val = line.split("=", 1)
            val = val.strip()
            if val:
                print(val)
                break
PY
)
    if [[ -n "${engine_root}" && -x "${engine_root}/Engine/Binaries/Linux/UnrealEditor" ]]; then
      printf '%s\n' "${engine_root}/Engine/Binaries/Linux/UnrealEditor"
      return 0
    fi
  fi

  local fallback="${HOME}/UnrealEngine/Engine/Binaries/Linux/UnrealEditor"
  if [[ -x "${fallback}" ]]; then
    printf '%s\n' "${fallback}"
    return 0
  fi

  echo "[ERRO] UnrealEditor não encontrado. Defina UE_EDITOR=/caminho/UnrealEditor." >&2
  return 1
}

resolve_map_path() {
  local arg="${1:-master}"
  case "${arg}" in
    ""|master|sim|2026)
      printf '%s\n' "/Game/Landscapes/Levels/MVG_SIMULATION_2026"
      ;;
    op1|sapecado)
      printf '%s\n' "/Game/Landscapes/Levels/S_MVG_OP1_SAPECADO"
      ;;
    op2|cianita)
      printf '%s\n' "/Game/Landscapes/Levels/S_MVG_OP2_CIANITA"
      ;;
    teste|test)
      printf '%s\n' "/Game/Landscapes/Levels/Teste789D"
      ;;
    /Game/*)
      printf '%s\n' "${arg}"
      ;;
    *)
      printf '%s\n' "/Game/Landscapes/Levels/${arg}"
      ;;
  esac
}

launch_sirv_ndisplay() {
  local script_dir project_dir uproject cfg_file
  script_dir="$(cd "$(dirname "${BASH_SOURCE[1]}")" && pwd)"
  project_dir="$(cd "${script_dir}/.." && pwd)"
  uproject="${project_dir}/MinaVargemGrande.uproject"
  cfg_file="${project_dir}/${CFG_REL_PATH}"

  if [[ ! -f "${uproject}" ]]; then
    echo "[ERRO] Projeto não encontrado: ${uproject}" >&2
    return 1
  fi
  if [[ ! -f "${cfg_file}" ]]; then
    echo "[ERRO] Configuração nDisplay não encontrada: ${cfg_file}" >&2
    return 1
  fi

  local packaged_bin=""
  local map_arg=""
  local -a extra_args=()

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --packaged)
        if [[ $# -lt 2 ]]; then
          echo "[ERRO] --packaged requer o caminho do executável Linux empacotado." >&2
          return 1
        fi
        packaged_bin="$2"
        shift 2
        ;;
      --)
        shift
        extra_args+=("$@")
        break
        ;;
      -*)
        extra_args+=("$1")
        shift
        ;;
      *)
        if [[ -z "${map_arg}" ]]; then
          map_arg="$1"
        else
          extra_args+=("$1")
        fi
        shift
        ;;
    esac
  done

  local map_path
  map_path="$(resolve_map_path "${map_arg}")"

  local win_x win_y res_x res_y
  read -r win_x win_y res_x res_y < <(python3 - "${cfg_file}" <<'PY'
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    data = json.load(f)
w = data["nDisplay"]["cluster"]["nodes"]["Node_3TV"]["window"]
print(int(w["x"]), int(w["y"]), int(w["w"]), int(w["h"]))
PY
)

  echo "[nDisplay] Config : ${cfg_file}"
  echo "[nDisplay] Mapa   : ${map_path}"
  echo "[nDisplay] Janela : ${res_x}x${res_y} @ (${win_x}, ${win_y})"

  local -a common_flags=(
    "-dc_cluster"
    "-dc_cfg=${cfg_file}"
    "-dc_node=Node_3TV"
    "-dc_dev_mono"
    "-nosplash"
    "-fixedseed"
    "-NoVerifyGC"
    "-noxrstereo"
    "-vulkan"
    "-useallavailablecores"
    "-windowed"
    "-forceres"
    "WinX=${win_x}"
    "WinY=${win_y}"
    "ResX=${res_x}"
    "ResY=${res_y}"
    "Log=${LOG_NAME}"
  )

  if [[ -n "${DISPLAY:-}" && -f "${script_dir}/span_ndisplay_window.py" ]]; then
    python3 "${script_dir}/span_ndisplay_window.py" "$$" "${win_x}" "${win_y}" "${res_x}" "${res_y}" &
  fi

  if [[ -n "${packaged_bin}" ]]; then
    if [[ ! -x "${packaged_bin}" ]]; then
      echo "[ERRO] Executável empacotado inválido ou sem permissão: ${packaged_bin}" >&2
      return 1
    fi
    exec "${packaged_bin}" "${map_path}" "${common_flags[@]}" "${extra_args[@]}"
  else
    local ue_editor
    ue_editor="$(resolve_ue_editor)"
    exec "${ue_editor}" "${uproject}" "${map_path}" -game "${common_flags[@]}" "${extra_args[@]}"
  fi
}
