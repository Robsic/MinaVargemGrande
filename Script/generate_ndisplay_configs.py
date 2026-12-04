#!/usr/bin/env python3
"""Gera presets .ndisplay (UE 5.0.3 JSON) para o simulador SIRV com 3 TVs e DevPreview."""

from __future__ import annotations

import argparse
import json
import os


def _make_viewport(vp_name: str, screen_id: str, x_offset: int, width: int, height: int) -> dict:
    """Cria a definição de um viewport nDisplay associado a uma tela física."""
    return {
        "camera": "SIRV_ViewPoint",
        "bufferRatio": 1,
        "gPUIndex": -1,
        "allowCrossGPUTransfer": False,
        "isShared": False,
        "overscan": {
            "bEnabled": False,
            "mode": "percent",
            "left": 0,
            "right": 0,
            "top": 0,
            "bottom": 0,
            "oversize": True,
        },
        "region": {
            "x": int(x_offset),
            "y": 0,
            "w": int(width),
            "h": int(height),
        },
        "projectionPolicy": {
            "type": "simple",
            "parameters": {
                "screen": screen_id,
            },
        },
    }


def build_ndisplay_config(
    *,
    description: str,
    tv_width_cm: float,
    tv_height_cm: float,
    eye_dist_cm: float,
    angle_deg: float,
    bezel_cm: float,
    screen_z_cm: float = 0.0,
    win_x: int,
    win_y: int,
    vp_w: int,
    vp_h: int,
) -> dict:
    """Constrói a estrutura JSON completa compatível com o parser JSON500 do nDisplay (UE 5.0.3)."""
    half_span = (tv_width_cm * 0.5) + bezel_cm

    return {
        "nDisplay": {
            "description": description,
            "version": "5.00",
            "assetPath": "",
            "misc": {
                "bFollowLocalPlayerCamera": True,
                "bExitOnEsc": True,
                "bOverrideViewportsFromExternalConfig": False,
            },
            "scene": {
                "xforms": {
                    "rig_origin": {
                        "parentId": "",
                        "location": {"x": 0.0, "y": 0.0, "z": 0.0},
                        "rotation": {"pitch": 0.0, "yaw": 0.0, "roll": 0.0},
                    },
                    "hinge_left": {
                        "parentId": "rig_origin",
                        "location": {"x": eye_dist_cm, "y": -half_span, "z": screen_z_cm},
                        "rotation": {"pitch": 0.0, "yaw": -angle_deg, "roll": 0.0},
                    },
                    "hinge_right": {
                        "parentId": "rig_origin",
                        "location": {"x": eye_dist_cm, "y": half_span, "z": screen_z_cm},
                        "rotation": {"pitch": 0.0, "yaw": angle_deg, "roll": 0.0},
                    },
                },
                "cameras": {
                    "SIRV_ViewPoint": {
                        "interpupillaryDistance": 6.4,
                        "swapEyes": False,
                        "stereoOffset": "none",
                        "parentId": "rig_origin",
                        "location": {"x": 0.0, "y": 0.0, "z": 0.0},
                        "rotation": {"pitch": 0.0, "yaw": 0.0, "roll": 0.0},
                    }
                },
                "screens": {
                    "screen_center": {
                        "size": {"width": tv_width_cm, "height": tv_height_cm},
                        "parentId": "rig_origin",
                        "location": {"x": eye_dist_cm, "y": 0.0, "z": screen_z_cm},
                        "rotation": {"pitch": 0.0, "yaw": 0.0, "roll": 0.0},
                    },
                    "screen_left": {
                        "size": {"width": tv_width_cm, "height": tv_height_cm},
                        "parentId": "hinge_left",
                        "location": {"x": 0.0, "y": -half_span, "z": 0.0},
                        "rotation": {"pitch": 0.0, "yaw": 0.0, "roll": 0.0},
                    },
                    "screen_right": {
                        "size": {"width": tv_width_cm, "height": tv_height_cm},
                        "parentId": "hinge_right",
                        "location": {"x": 0.0, "y": half_span, "z": 0.0},
                        "rotation": {"pitch": 0.0, "yaw": 0.0, "roll": 0.0},
                    },
                },
            },
            "cluster": {
                "primaryNode": {
                    "id": "Node_3TV",
                    "ports": {
                        "ClusterSync": 41001,
                        "ClusterEventsJson": 41003,
                        "ClusterEventsBinary": 41004,
                    },
                },
                "sync": {
                    "renderSyncPolicy": {
                        "type": "none",
                        "parameters": {},
                    },
                    "inputSyncPolicy": {
                        "type": "ReplicatePrimary",
                        "parameters": {},
                    },
                },
                "network": {
                    "ConnectRetriesAmount": "300",
                    "ConnectRetryDelay": "1000",
                    "GameStartBarrierTimeout": "18000000",
                    "FrameStartBarrierTimeout": "1800000",
                    "FrameEndBarrierTimeout": "1800000",
                    "RenderSyncBarrierTimeout": "1800000",
                },
                "failover": {
                    "failoverPolicy": "Disabled",
                },
                "nodes": {
                    "Node_3TV": {
                        "host": "127.0.0.1",
                        "sound": True,
                        "fullScreen": False,
                        "window": {
                            "x": int(win_x),
                            "y": int(win_y),
                            "w": int(vp_w * 3),
                            "h": int(vp_h),
                        },
                        "postprocess": {},
                        "viewports": {
                            "VP_Left": _make_viewport("VP_Left", "screen_left", 0, vp_w, vp_h),
                            "VP_Center": _make_viewport("VP_Center", "screen_center", vp_w, vp_w, vp_h),
                            "VP_Right": _make_viewport("VP_Right", "screen_right", vp_w * 2, vp_w, vp_h),
                        },
                        "outputRemap": {
                            "bEnable": False,
                            "dataSource": "mesh",
                            "staticMeshAsset": "",
                            "externalFile": "",
                        },
                    }
                },
            },
            "customParameters": {},
            "diagnostics": {
                "simulateLag": False,
                "minLagTime": 0.01,
                "maxLagTime": 0.5,
            },
        }
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gera arquivos .ndisplay do SIRV (DevPreview e Lab 3 TVs).")
    parser.add_argument("--tv-width", type=float, default=132.8, help="Largura física ativa de cada TV em cm (padrão: 132.8).")
    parser.add_argument("--tv-height", type=float, default=74.7, help="Altura física ativa de cada TV em cm (padrão: 74.7).")
    parser.add_argument("--eye-dist", type=float, default=115.0, help="Distância dos olhos do operador à TV central em cm (padrão: 115.0).")
    parser.add_argument("--angle", type=float, default=70.2, help="Ângulo das TVs laterais em graus (padrão: 70.2).")
    parser.add_argument("--bezel", type=float, default=1.35, help="Largura da borda (bezel) entre TVs em cm (padrão: 1.35).")
    parser.add_argument("--screen-z", type=float, default=0.0, help="Altura do centro das TVs acima dos olhos do operador em cm (padrão: 0.0).")

    parser.add_argument("--lab-win-x", type=int, default=1920, help="Posição X da janela no lab (padrão: 1920).")
    parser.add_argument("--lab-win-y", type=int, default=0, help="Posição Y da janela no lab (padrão: 0).")
    parser.add_argument("--lab-tv-w", type=int, default=1920, help="Largura em px de cada TV no lab (padrão: 1920).")
    parser.add_argument("--lab-tv-h", type=int, default=1080, help="Altura em px de cada TV no lab (padrão: 1080).")

    parser.add_argument("--dev-win-x", type=int, default=0, help="Posição X da janela DevPreview (padrão: 0).")
    parser.add_argument("--dev-win-y", type=int, default=100, help="Posição Y da janela DevPreview (padrão: 100).")
    parser.add_argument("--dev-vp-w", type=int, default=640, help="Largura em px de cada viewport DevPreview (padrão: 640).")
    parser.add_argument("--dev-vp-h", type=int, default=360, help="Altura em px de cada viewport DevPreview (padrão: 360).")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(project_dir, "Config", "nDisplay")
    os.makedirs(out_dir, exist_ok=True)

    presets = {
        "SIRV_3TVs_DevPreview.ndisplay": build_ndisplay_config(
            description="SIRV 3 TVs DevPreview (1 monitor)",
            tv_width_cm=args.tv_width,
            tv_height_cm=args.tv_height,
            eye_dist_cm=args.eye_dist,
            angle_deg=args.angle,
            bezel_cm=args.bezel,
            screen_z_cm=args.screen_z,
            win_x=args.dev_win_x,
            win_y=args.dev_win_y,
            vp_w=args.dev_vp_w,
            vp_h=args.dev_vp_h,
        ),
        "SIRV_3TVs_Lab.ndisplay": build_ndisplay_config(
            description="SIRV 3 TVs Lab Production (5760x1080)",
            tv_width_cm=args.tv_width,
            tv_height_cm=args.tv_height,
            eye_dist_cm=args.eye_dist,
            angle_deg=args.angle,
            bezel_cm=args.bezel,
            screen_z_cm=args.screen_z,
            win_x=args.lab_win_x,
            win_y=args.lab_win_y,
            vp_w=args.lab_tv_w,
            vp_h=args.lab_tv_h,
        ),
    }

    for filename, payload in presets.items():
        out_path = os.path.join(out_dir, filename)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent="\t")
            f.write("\n")
        win = payload["nDisplay"]["cluster"]["nodes"]["Node_3TV"]["window"]
        print(
            f"[nDisplay] Gerado: {out_path} "
            f"(window={win['w']}x{win['h']} @ ({win['x']}, {win['y']}))"
        )


if __name__ == "__main__":
    main()
