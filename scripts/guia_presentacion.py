"""Genera la guía de la presentación en PDF: gráficas a partir de los resultados del repositorio y un documento HTML que se imprime
con el navegador del equipo (Edge o Chrome en modo sin ventana).

Uso, desde la carpeta del repositorio:
  .venv\\Scripts\\python scripts\\guia_presentacion.py

Salidas: presentacion/guia_presentacion.pdf, presentacion/guia_presentacion.html y presentacion/figuras/*.png.
Todas las cifras se leen de resultados/; si un archivo falta, el script se detiene.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
RES = RAIZ / "resultados"
SAL = RAIZ / "presentacion"
FIG = SAL / "figuras"

AZUL, NARANJA, AGUA, AZUL_OSCURO = "#257de0", "#f47230", "#00b894", "#1757ac"
GRIS, GRIS_CLARO, TEXTO, TEXTO2, REJILLA = "#9e9e9e", "#d6d6d6", "#191919", "#666666", "#ececec"
SECUENCIAL = LinearSegmentedColormap.from_list("azul", ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])

plt.rcParams.update({
    "font.family": ["Segoe UI", "DejaVu Sans"], "font.size": 9, "axes.edgecolor": GRIS_CLARO, "axes.labelcolor": TEXTO2,
    "xtick.color": TEXTO2, "ytick.color": TEXTO2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": False, "figure.dpi": 110, "savefig.dpi": 220, "legend.frameon": False, "text.color": TEXTO,
})


def L(p: str) -> dict:
    return json.load(open(RES / p, encoding="utf-8"))


def coma(x: float, d: int = 1) -> str:
    s = f"{x:,.{d}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return s


def miles(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def guardar(fig, nombre: str) -> str:
    fig.savefig(FIG / nombre, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return f"figuras/{nombre}"


def rejilla_y(ax):
    ax.yaxis.grid(True, color=REJILLA, linewidth=0.8)
    ax.set_axisbelow(True)


def rejilla_x(ax):
    ax.xaxis.grid(True, color=REJILLA, linewidth=0.8)
    ax.set_axisbelow(True)


# ---------------------------------------------------------------- gráficas

def g_mapa_calor(r: dict) -> str:
    c = r["critico"]
    zonas, m = c["zonas"], c["matriz"]
    orden = sorted(range(len(zonas)), key=lambda i: -sum(m[i]))
    datos = [[m[i][h] * 100 for h in range(24)] for i in orden]
    fig, ax = plt.subplots(figsize=(6.8, 3.6))
    im = ax.imshow(datos, cmap=SECUENCIAL, vmin=0, vmax=45, aspect="auto")
    ax.set_yticks(range(len(orden)), [zonas[i] for i in orden], fontsize=8)
    ax.set_xticks(range(24), [str(h) for h in range(24)], fontsize=7.5)
    ax.set_xlabel("Hora del día")
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks([x - 0.5 for x in range(25)], minor=True)
    ax.set_yticks([y - 0.5 for y in range(len(orden) + 1)], minor=True)
    ax.grid(which="minor", color="white", linewidth=1.2)
    ax.tick_params(which="minor", length=0)
    ax.tick_params(length=0)
    for fi, fila in enumerate(datos):
        for h, v in enumerate(fila):
            if v >= 30:
                ax.text(h, fi, f"{v:.0f}", ha="center", va="center", fontsize=6.5, color="white")
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("% de días con la hora saturada", color=TEXTO2, fontsize=8)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7.5, length=0)
    return guardar(fig, "g01_mapa_calor.png")


def g_lluvia(r: dict) -> str:
    filas = r["lluvia"]["filas"]
    nombres = {"ligera": "Ligera (menos de 2,5 mm)", "moderada": "Moderada (2,5 a 7,6 mm)", "fuerte": "Fuerte (más de 7,6 mm)",
               "toda lluvia": "Toda la lluvia"}
    filas = list(reversed(filas))
    fig, ax = plt.subplots(figsize=(6.8, 2.2))
    for i, f in enumerate(filas):
        s, l = f["sat_base_seca"] * 100, f["sat_lluvia"] * 100
        ax.plot([s, l], [i, i], color=GRIS_CLARO, linewidth=2.5, zorder=1)
        ax.scatter([s], [i], s=55, color=GRIS, zorder=2, edgecolor="white", linewidth=1.5)
        ax.scatter([l], [i], s=55, color=AZUL, zorder=2, edgecolor="white", linewidth=1.5)
        ax.text(s - 1.2, i, f"{coma(s)} %", ha="right", va="center", fontsize=8, color=TEXTO2)
        ax.text(l + 1.2, i, f"{coma(l)} %", ha="left", va="center", fontsize=8, color=TEXTO)
    ax.set_yticks(range(len(filas)), [nombres[f["categoria"]] for f in filas])
    ax.set_xlim(-6, 45)
    ax.set_xlabel("% de horas-zona saturadas")
    ax.xaxis.set_major_formatter(lambda x, _: f"{x:.0f} %")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    rejilla_x(ax)
    ax.legend(handles=[Line2D([], [], marker="o", ls="", color=GRIS, label="Seco comparable"),
                       Line2D([], [], marker="o", ls="", color=AZUL, label="Con lluvia")],
              loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=8)
    return guardar(fig, "g02_lluvia.png")


def g_mecanismo(r: dict) -> str:
    filas = [f for f in r["lluvia"]["filas"]]
    nombres = {"ligera": "Ligera", "moderada": "Moderada", "fuerte": "Fuerte", "toda lluvia": "Toda la lluvia"}
    filas = list(reversed(filas))
    fig, ax = plt.subplots(figsize=(6.8, 2.3))
    h = 0.36
    for i, f in enumerate(filas):
        p, c = f["cambio_pedidos"] * 100, f["cambio_conectados"] * 100
        ax.barh(i + h / 2 + 0.02, p, height=h, color=AZUL)
        ax.barh(i - h / 2 - 0.02, c, height=h, color=NARANJA)
        for v, y in ((p, i + h / 2 + 0.02), (c, i - h / 2 - 0.02)):
            et = "0 %" if abs(v) < 0.5 else f"{'+' if v > 0 else '−'}{coma(abs(v), 0)} %"
            ax.text(v + (0.6 if v >= 0 else -0.6), y, et, va="center", ha="left" if v >= 0 else "right", fontsize=8)
    ax.axvline(0, color=TEXTO2, linewidth=0.8)
    ax.set_yticks(range(len(filas)), [nombres[f["categoria"]] for f in filas])
    ax.set_xlim(-20, 31)
    ax.xaxis.set_major_formatter(lambda x, _: f"{x:+.0f} %".replace("-", "−") if x else "0")
    ax.set_xlabel("Cambio frente al seco comparable")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    rejilla_x(ax)
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=AZUL, label="Pedidos"),
                       plt.Rectangle((0, 0), 1, 1, color=NARANJA, label="Repartidores conectados")],
              loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=8)
    return guardar(fig, "g03_mecanismo.png")


def g_territorial(r: dict) -> str:
    zonas = sorted(r["territorial"]["zonas"], key=lambda z: z["dif"])
    fig, ax = plt.subplots(figsize=(6.8, 3.2))
    for i, z in enumerate(zonas):
        d, (a, b) = z["dif"] * 100, z["ic"]
        ax.plot([a * 100, b * 100], [i, i], color=GRIS_CLARO if z["bajo_soporte"] else "#9dc8f7", linewidth=2.2, zorder=1)
        ax.scatter([d], [i], s=42, zorder=2, color="white" if z["bajo_soporte"] else AZUL,
                   edgecolor=GRIS if z["bajo_soporte"] else AZUL, linewidth=1.5)
        ax.text(b * 100 + 1.5, i, f"+{coma(d, 0)}", va="center", fontsize=7.5, color=TEXTO2)
    ax.axvline(0, color=TEXTO2, linewidth=0.8)
    ax.set_yticks(range(len(zonas)), [z["zona"] for z in zonas], fontsize=8)
    ax.set_xlabel("Diferencia en puntos de % de horas saturadas, lluvia frente a seco comparable")
    ax.set_xlim(-10, 72)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    rejilla_x(ax)
    ax.legend(handles=[Line2D([], [], marker="o", ls="-", color="#9dc8f7", markerfacecolor=AZUL, markeredgecolor=AZUL,
                              label="Estimación e intervalo por día"),
                       Line2D([], [], marker="o", ls="-", color=GRIS_CLARO, markerfacecolor="white", markeredgecolor=GRIS,
                              label="Poco soporte: se agrupa")], loc="lower right", fontsize=7.5)
    return guardar(fig, "g04_territorial.png")


def g_pago_quintiles(r: dict) -> str:
    q = r["pago"]["quintiles"]
    c = [coma(x) for x in q["cortes_mxn"]]
    etiquetas = [f"hasta {c[0]}", f"{c[0]} a {c[1]}", f"{c[1]} a {c[2]}", f"{c[2]} a {c[3]}", f"más de {c[3]}"]
    seco = [v * 100 for v in q["seco"]]
    lluvia = [None if v is None else v * 100 for v in q["lluvia"]]
    x = list(range(5))
    fig, ax = plt.subplots(figsize=(6.8, 2.2))
    ax.plot(x, seco, color=GRIS, linewidth=2, marker="o", markersize=6, markeredgecolor="white")
    xl = [i for i in x if lluvia[i] is not None]
    ax.plot(xl, [lluvia[i] for i in xl], color=AZUL, linewidth=2, marker="o", markersize=6, markeredgecolor="white")
    for i in xl:
        ax.text(i, lluvia[i] + 2.6, f"{coma(lluvia[i], 0)} %", ha="center", fontsize=8)
    for i in x:
        ax.text(i, seco[i] - 5.5, f"{coma(seco[i], 0)} %", ha="center", fontsize=8, color=TEXTO2)
    ax.text(4.1, lluvia[4], "Con lluvia", va="center", fontsize=8, color=TEXTO)
    ax.text(4.1, seco[4], "Seco", va="center", fontsize=8, color=TEXTO2)
    ax.text(0, 30, "sin horas\ncon lluvia", ha="center", fontsize=7.5, color=TEXTO2)
    ax.set_xticks(x, etiquetas)
    ax.set_xlim(-0.4, 4.7)
    ax.set_ylim(-9, 50)
    ax.set_xlabel("Pago por pedido en la hora (MXN), por quintiles")
    ax.set_ylabel("% de horas-zona saturadas")
    ax.yaxis.set_major_formatter(lambda y, _: f"{y:.0f} %")
    rejilla_y(ax)
    return guardar(fig, "g05_pago_quintiles.png")


def g_patron(p: dict) -> str:
    ev = [dict(e, reservado=False) for e in p["eventos_entrenamiento"]] + [dict(e, reservado=True) for e in p["eventos_reservados"]]
    meses = {"03": "mar"}
    fig, ax = plt.subplots(figsize=(6.8, 3.2))
    ax.axvspan(0.6, 1.0, color="#fdf1ea", zorder=0)
    ax.axvline(1.0, color=GRIS, linewidth=0.8, linestyle="--")
    ax.axvline(p["pago_objetivo"]["refuerzo_minimo_observado"], color=GRIS, linewidth=0.8, linestyle=":")
    ax.text(1.006, 74, "pago igual a la\nreferencia seca", fontsize=7.5, color=TEXTO2, va="top")
    ax.text(1.128, 60, "refuerzo mínimo\nobservado (1,125)", fontsize=7.5, color=TEXTO2, va="top")
    for e in ev:
        col = AZUL if e["con_refuerzo"] else NARANJA
        ax.scatter([e["refuerzo_pago"]], [e["pct_saturadas"]], s=70, zorder=3,
                   color="white" if e["reservado"] else col, edgecolor=col, linewidth=2)
        d = e["fecha"][8:].lstrip("0") + " " + meses[e["fecha"][5:7]]
        etiqueta = f"{d}, {e['horas']} h"
        dx, ha = {"2024-03-28": (-0.014, "right"), "2024-03-08": (0, "center")}.get(e["fecha"], (0.012, "left"))
        dy = {"2024-03-28": 0, "2024-03-08": 7, "2024-03-25": -5}.get(e["fecha"], 3)
        ax.text(e["refuerzo_pago"] + dx, e["pct_saturadas"] + dy, etiqueta, fontsize=7.5, ha=ha, va="center")
    ax.set_xlim(0.6, 1.5)
    ax.set_ylim(-6, 112)
    ax.set_xlabel("Pago por pedido en el episodio frente a la referencia seca (1 = igual)")
    ax.set_ylabel("% de horas-zona saturadas")
    ax.xaxis.set_major_formatter(lambda x, _: coma(x, 2))
    ax.yaxis.set_major_formatter(lambda y, _: f"{y:.0f} %")
    rejilla_y(ax)
    ax.legend(handles=[Line2D([], [], marker="o", ls="", color=NARANJA, label="Sin refuerzo"),
                       Line2D([], [], marker="o", ls="", color=AZUL, label="Con refuerzo"),
                       Line2D([], [], marker="o", ls="", markerfacecolor="white", markeredgecolor=GRIS,
                              label="Hueco: semana de evaluación")], loc="upper right", fontsize=7.5)
    return guardar(fig, "g06_patron_lluvia_pago.png")


def g_evaluacion(e: dict) -> str:
    nombres = {"v1: regla horaria simple": ("Regla horaria simple", (0.012, -0.045)),
               "v1: motor con lluvia conocida": ("Motor v1", (0.012, -0.04)),
               "v2: R2 lluvia en hora pico": ("R2 sola", (-0.012, -0.05)),
               "v2: R1 o R2": ("Regla horaria o R2", (0.012, 0.04)),
               "v1: motor o v2 R2": ("Motor v1 más R2", (0.014, -0.012))}
    fig, ax = plt.subplots(figsize=(6.8, 3.2))
    for k, v in e["variantes"].items():
        g = v["global"]
        nombre, (dx, dy) = nombres[k]
        destacado = k == "v1: motor o v2 R2"
        ax.scatter([g["precision"]], [g["cobertura"]], s=80 if destacado else 55, zorder=3,
                   color=AZUL if destacado else GRIS, edgecolor="white", linewidth=1.5)
        texto = f"{nombre}\nprecisión {coma(g['precision'] * 100, 0)} %, cobertura {coma(g['cobertura'] * 100, 0)} %"
        ax.text(g["precision"] + dx, g["cobertura"] + dy, texto, fontsize=7.5, va="center",
                ha="right" if dx < 0 else "left", color=TEXTO if destacado else TEXTO2)
    ax.set_xlim(0.2, 1.0)
    ax.set_ylim(0.38, 0.95)
    ax.set_xlabel("Precisión: alertas que acertaron")
    ax.set_ylabel("Cobertura: eventos avisados")
    ax.xaxis.set_major_formatter(lambda x, _: f"{x * 100:.0f} %")
    ax.yaxis.set_major_formatter(lambda y, _: f"{y * 100:.0f} %")
    rejilla_y(ax)
    rejilla_x(ax)
    return guardar(fig, "g07_evaluacion.png")


def g_reproduccion(v1: dict, v2: dict) -> str:
    filas = [("Motor v1 más R2", v2), ("Motor v1", v1)]
    fig, ax = plt.subplots(figsize=(6.8, 1.9))
    for i, (nombre, r) in enumerate(filas):
        c = r["cierre"]
        izq = 0
        for clave, col in (("aciertos", AZUL), ("falsas_alarmas", NARANJA), ("omitidos", AGUA)):
            ancho = c[clave]
            ax.barh(i, ancho, left=izq, color=col, height=0.55, edgecolor="white", linewidth=1.5)
            if ancho >= 3:
                ax.text(izq + ancho / 2, i, str(ancho), ha="center", va="center", fontsize=8, color="white")
            izq += ancho
        ax.text(izq + 1.5, i, f"{r['alertas']} alertas, {r['mensajes']} mensajes", va="center", fontsize=8, color=TEXTO2)
    ax.set_yticks(range(len(filas)), [f[0] for f in filas])
    ax.set_xlim(0, 128)
    ax.set_xlabel("Número de horas-zona")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=AZUL, label="Aciertos"),
                       plt.Rectangle((0, 0), 1, 1, color=NARANJA, label="Falsas alarmas"),
                       plt.Rectangle((0, 0), 1, 1, color=AGUA, label="Saturaciones omitidas")],
              loc="upper center", bbox_to_anchor=(0.45, 1.32), ncol=3, fontsize=8)
    return guardar(fig, "g08_reproduccion_28mar.png")


def g_gasto(g: dict) -> str:
    re = g["reasignacion"]
    filas = [("Cubrir los 4 episodios sin refuerzo\nal objetivo (1,22)", re["costo_de_cubrirlos_al_objetivo_mxn"], AZUL_OSCURO),
             ("Cubrirlos al refuerzo mínimo\nobservado (1,125)", re["costo_de_cubrir_eventos_sin_refuerzo_al_minimo_mxn"], AZUL),
             ("Pagado sobre la referencia en horas\nde poca demanda (4 días)", re["presupuesto_liberado_mxn"], GRIS)]
    fig, ax = plt.subplots(figsize=(6.8, 1.9))
    for i, (n, v, col) in enumerate(filas):
        ax.barh(i, v, color=col, height=0.55)
        ax.text(v + 1500, i, f"{miles(v)} MXN", va="center", fontsize=8)
    ax.set_yticks(range(len(filas)), [f[0] for f in filas], fontsize=8)
    ax.set_xlim(0, 130000)
    ax.xaxis.set_major_formatter(lambda x, _: miles(x))
    ax.set_xlabel("MXN en marzo")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    rejilla_x(ax)
    return guardar(fig, "g09_gasto.png")


def g_fechas_pago(f: dict) -> str:
    dias = f["indice_por_dia"]
    pago = set(f["ventanas"]["principal"]["dias_de_pago"])
    x = [int(d["fecha"][8:]) for d in dias]
    y = [d["indice"] for d in dias]
    fig, ax = plt.subplots(figsize=(6.8, 2.5))
    for d in dias:
        if d["dia"] in ("sáb", "dom"):
            ax.axvspan(int(d["fecha"][8:]) - 0.5, int(d["fecha"][8:]) + 0.5, color="#f4f4f4", zorder=0)
    ax.axhline(1.0, color=GRIS, linewidth=0.8)
    ax.plot(x, y, color=GRIS, linewidth=1.5, zorder=2)
    ax.scatter([xi for xi, d in zip(x, dias) if d["fecha"] not in pago], [yi for yi, d in zip(y, dias) if d["fecha"] not in pago],
               s=22, color=GRIS, zorder=3)
    ax.scatter([xi for xi, d in zip(x, dias) if d["fecha"] in pago], [yi for yi, d in zip(y, dias) if d["fecha"] in pago],
               s=45, color=NARANJA, zorder=4, edgecolor="white", linewidth=1.2)
    ax.set_xticks(range(1, 31, 2))
    ax.set_xlim(0.5, 30.5)
    ax.set_ylim(0.96, 1.045)
    ax.yaxis.set_major_formatter(lambda v, _: coma(v, 2))
    ax.set_xlabel("Día de marzo de 2024 (sombreado: fin de semana)")
    ax.set_ylabel("Índice de pedidos")
    rejilla_y(ax)
    ax.legend(handles=[Line2D([], [], marker="o", ls="", color=NARANJA, label="Día de pago o día siguiente (1-2, 15-16, 29-30)"),
                       Line2D([], [], marker="o", ls="", color=GRIS, label="Resto de días")], loc="lower center",
              bbox_to_anchor=(0.5, 1.0), fontsize=7.5, ncol=2)
    return guardar(fig, "g10_fechas_de_pago.png")


# ---------------------------------------------------------------- documento

CSS = """
@page { size: Letter; margin: 18mm 18mm 18mm 18mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt; line-height: 1.45; color: #191919; }
h1 { font-size: 26pt; font-weight: 600; margin: 0 0 6pt 0; }
h2 { font-size: 15pt; font-weight: 600; margin: 0 0 4pt 0; break-before: page; }
h3 { font-size: 11.5pt; font-weight: 600; margin: 14pt 0 4pt 0; }
p { margin: 0 0 7pt 0; }
.portada { height: 225mm; break-after: page; display: flex; flex-direction: column; justify-content: center; }
.portada .sub { font-size: 14pt; color: #444; margin-bottom: 26pt; }
.portada .meta { font-size: 10pt; color: #666; }
.tiempo { color: #666; font-size: 10pt; margin: 0 0 10pt 0; }
.guion { break-inside: avoid; border-left: 3px solid #257de0; padding: 2pt 0 2pt 10pt; margin: 6pt 0 10pt 0; }
.guion p:last-child { margin-bottom: 0; }
.nota { color: #555; font-size: 9pt; }
figure { margin: 8pt 0 12pt 0; break-inside: avoid; }
figure img { width: 100%; }
figcaption { font-size: 8.8pt; color: #555; margin-top: 3pt; }
figcaption .n { color: #191919; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 12pt 0; font-size: 9pt; break-inside: auto; }
th { text-align: left; font-weight: 600; border-bottom: 1.2px solid #999; padding: 4pt 6pt 4pt 0; vertical-align: bottom; }
td { border-bottom: 0.6px solid #ddd; padding: 4pt 6pt 4pt 0; vertical-align: top; }
tr { break-inside: avoid; }
td.num, th.num { text-align: right; white-space: nowrap; }
code { font-family: Consolas, monospace; font-size: 8.6pt; background: #f4f4f4; padding: 0 2pt; }
pre { font-family: Consolas, monospace; font-size: 8.4pt; background: #f6f6f6; padding: 6pt 8pt; white-space: pre-wrap; margin: 4pt 0 10pt 0; break-inside: avoid; }
.mensaje { background: #eef5fd; border-radius: 6pt; padding: 7pt 10pt; margin: 4pt 0 10pt 0; font-size: 9.6pt; break-inside: avoid; }
.bloque { break-inside: avoid; }
"""


def figura(n: int, src: str, titulo: str, pie: str) -> str:
    return (f'<figure><img src="{src}"><figcaption><span class="n">Figura {n}. {titulo}</span> {pie}</figcaption></figure>')


def documento(f: dict, d: dict) -> str:
    r, e, g, fp, ct, v1, v2 = d["r"], d["e"], d["g"], d["fp"], d["ct"], d["v1"], d["v2"]
    tot = r["critico"]["total"]
    sec = tot["eventos_en_seco"] / tot["eventos"] * 100
    toda = [x for x in r["lluvia"]["filas"] if x["categoria"] == "toda lluvia"][0]
    va = {k: x["global"] for k, x in e["variantes"].items()}
    hor, mot, r2, mr2 = (va["v1: regla horaria simple"], va["v1: motor con lluvia conocida"], va["v2: R2 lluvia en hora pico"],
                         va["v1: motor o v2 R2"])
    hk = ct["variantes"]["v1 más R2"]
    haiku_t, haiku_n = hk["redactar_todas"]["claude-haiku-5-5"], hk["redactar_solo_nuevas_y_escaladas"]["claude-haiku-5-5"]
    re = g["reasignacion"]
    sp = fp["ventanas"]["solo_dia_de_pago"]
    pct = lambda x: coma(x * 100, 0)  # noqa: E731

    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>Guía de la presentación</title>
<style>{CSS}</style></head><body>

<div class="portada">
<h1>Balance operativo en Monterrey</h1>
<div class="sub">Guía para la presentación del caso</div>
<div class="meta">Diagnóstico de saturación por zona y hora, motor de alertas con pronóstico de lluvia y entrega por Telegram.<br>
Datos de 14 zonas, del 1 al 30 de marzo de 2024. Todas las cifras proceden de los resultados del repositorio.</div>
</div>

<h2 style="break-before: auto">Cómo usar esta guía</h2>
<p>Cada bloque de la presentación ocupa una sección con su tiempo, lo que conviene decir, las gráficas que lo apoyan y la frase de
paso al bloque siguiente. El texto con línea azul a la izquierda es un guion para decir en voz alta; no hace falta leerlo literal,
pero las cifras sí deben citarse tal como aparecen. Debajo de cada figura hay una línea con lo que conviene señalar en ella.</p>
<p>Las cifras se distinguen en tres tipos. Lo que se calculó sobre el histórico es un resultado. Lo que se obtuvo usando la lluvia
observada como si fuera el pronóstico es una simulación. Lo que no se ha implementado es una propuesta. Conviene decir en cada caso
de cuál se trata, porque es la primera pregunta que hará cualquier persona que conozca la operación.</p>

<table>
<tr><th>Minuto</th><th class="num">Duración</th><th>Bloque</th><th>Qué se muestra</th></tr>
<tr><td>0 a 3</td><td class="num">3 min</td><td>Contexto y enfoque</td><td>Cómo se interpretó el problema, la cifra de apertura y qué se priorizó</td></tr>
<tr><td>3 a 11</td><td class="num">8 min</td><td>Módulo 1</td><td>P1 a P5: horas críticas, lluvia y su mecanismo, zonas sensibles, fechas de pago ineficiente, pago y saturación (figuras 1 a 7)</td></tr>
<tr><td>11 a 16</td><td class="num">5 min</td><td>Módulo 2</td><td>Open-Meteo, umbral, anticipación, pago objetivo, evaluación, reproducción y motor en vivo (figuras 8 y 9)</td></tr>
<tr><td>16 a 21</td><td class="num">5 min</td><td>Módulo 3</td><td>El mensaje, el validador y la demostración en vivo en Telegram</td></tr>
<tr><td>21 a 25</td><td class="num">4 min</td><td>Decisiones técnicas</td><td>Arquitectura, elección del modelo, memoria, entrega y presupuesto de pago (figura 10)</td></tr>
<tr><td>25 a 27</td><td class="num">2 min</td><td>Limitaciones</td><td>Qué falta medir y qué se haría con más tiempo o datos</td></tr>
<tr><td>27 a 37</td><td class="num">10 min</td><td>Preguntas</td><td>Las tres preguntas de arquitectura del caso y otras previsibles (figura 11)</td></tr>
</table>
<p class="nota">Es la estructura sugerida por el caso. Sus tiempos suman 37 minutos aunque la sesión se anuncia de 30; conviene confirmar
si las preguntas quedan dentro o fuera de esos 30.</p>

<div class="bloque"><h3>Antes de empezar</h3>
<table>
<tr><th>Comprobación</th><th>Cómo hacerla</th></tr>
<tr><td>El Excel está en su ruta</td><td><code>C:\\Users\\User\\Downloads\\rappi_delivery_case_data.xlsx</code></td></tr>
<tr><td>El motor en vivo responde</td><td>El comando de la sección del módulo 2, unos minutos antes</td></tr>
<tr><td>La demostración funciona sin enviar</td><td><code>.venv\\Scripts\\python scripts\\demo_telegram.py --ensayo</code> desde la carpeta del repositorio, unos minutos antes</td></tr>
<tr><td>Credenciales cargadas en la terminal de la demostración</td><td>Las dos variables de entorno, <code>TELEGRAM_BOT_TOKEN</code> y <code>TELEGRAM_CHAT_ID</code>, definidas en esa misma ventana</td></tr>
<tr><td>Telegram abierto en el chat del bot</td><td>Telegram Web en una pestaña aparte, visible para el público</td></tr>
<tr><td>El bot continuo está detenido</td><td>Si se dejó corriendo, Ctrl+C en su terminal, para que sus avisos de registro no se mezclen con la demostración</td></tr>
<tr><td>Páginas abiertas</td><td><code>resultados/pagina.html</code>, <code>resultados/pagina_v2.html</code> y <code>resultados/etapa4_v2/pagina_agente.html</code> como respaldo</td></tr>
</table></div>

<h2>Bloque 1. Contexto y enfoque</h2>
<p class="tiempo">3 minutos. Minuto 0 a 3.</p>
<div class="guion">
<p>Monterrey opera con 14 zonas de reparto. Durante marzo de 2024 se registró, hora por hora y zona por zona, cuántos pedidos
entraron y cuántos repartidores estaban conectados. El indicador que guía todo el trabajo es el cociente entre ambos: pedidos por
repartidor conectado.</p>
<p>Por debajo de 0,5 hay sobreoferta, y se paga a repartidores que esperan sin pedidos. Por encima de 1,8 hay saturación y los
pedidos se retrasan. Entre 0,9 y 1,2 la zona está sana.</p>
<p>En el mes hubo {tot['eventos']} horas-zona saturadas, el {coma(tot['eventos'] / tot['horas_validas'] * 100)} % del total, y en
ellas entraron {miles(tot['pedidos_expuestos'])} pedidos. La pregunta es cuándo y dónde ocurre, qué lo provoca y qué ajuste de
pago conviene hacer con anticipación.</p>
<p>La respuesta tiene tres piezas: un diagnóstico del histórico, un motor que convierte el pronóstico de lluvia en alertas con un
pago sugerido y un agente que entrega esas alertas por Telegram. Cada cifra se reproduce con los comandos del
repositorio.</p>
<p>Prioricé el diagnóstico. Cada umbral y cada monto del motor salen de él, y el agente solo redacta lo que el motor decide. Por eso
la mayor parte del tiempo va al módulo 1.</p>
</div>
<p class="nota">Paso al bloque siguiente: "Empiezo por dónde y cuándo se satura la operación."</p>
<p class="nota">Si se va de tiempo, el último párrafo se puede resumir en una frase. La cifra de apertura no se debe omitir.</p>

<h2>Bloque 2. Módulo 1: diagnóstico operacional</h2>
<p class="tiempo">8 minutos. Minuto 3 a 11. Alrededor de un minuto por pregunta y figura.</p>

<h3>P1. Horas y zonas críticas</h3>
<div class="guion"><p>La saturación no está repartida a lo largo del día. Se concentra en dos franjas, de 12 a 14 y de 19 a 21, y aparece en
las 14 zonas. A las 14 horas se saturó el 28 % de las combinaciones de zona y día. Fuera de las dos franjas casi no aparece. Las
celdas más críticas son MTY_Guadalupe a las 14 horas y Mitras Centro a las 13, con 12 de 30 días cada una.</p></div>
{figura(1, f['g01'], 'Porcentaje de días en que cada zona estuvo saturada a cada hora.',
        'Ratio mayor que 1,8. Zonas ordenadas de más a menos horas saturadas; se rotulan las celdas de 30 % o más. Qué señalar: las dos franjas verticales.')}
<p class="nota">Límite que conviene decir: los {miles(tot['pedidos_expuestos'])} pedidos entraron en horas saturadas, pero eso no
prueba que se perdieran. Son pedidos expuestos.</p>

<h3>P2. La lluvia como factor externo</h3>
<div class="guion"><p>Con lluvia, la proporción de horas saturadas pasa de {coma(toda['sat_base_seca'] * 100)} % a
{coma(toda['sat_lluvia'] * 100)} %. La comparación se hace contra la misma zona, la misma hora y el mismo tipo de día en seco. La
diferencia es de {coma(toda['dif_sat'] * 100)} puntos, con un intervalo de {coma(toda['dif_sat_ic'][0] * 100)} a
{coma(toda['dif_sat_ic'][1] * 100)}.</p>
<p>Aun así, {tot['eventos_en_seco']} de las {tot['eventos']} horas saturadas, el {coma(sec, 0)} %, ocurrieron en seco. Un sistema
que solo mire el clima dejaría fuera dos de cada tres.</p></div>
{figura(2, f['g02'], 'Porcentaje de horas-zona saturadas con lluvia y en seco comparable, por intensidad.',
        'Intensidad según los cortes horarios de la AMS. Qué señalar: el salto ya aparece con lluvia ligera; la fuerte suma solo 9 horas en la ciudad y su intervalo es amplio.')}

<div class="bloque">
<h3>P2. Qué mueve el ratio cuando llueve</h3>
<div class="guion"><p>El ratio sube por dos vías: entran más pedidos o se conectan menos repartidores. Con lluvia ligera pesan las
dos: los pedidos suben 11 % y los conectados caen 14 %. Con lluvia fuerte, los conectados casi no cambian y los pedidos suben 25 %.
En conjunto, el {coma(toda['parte_log_por_pedidos'] * 100, 0)} % del aumento del ratio viene de la demanda.</p></div>
{figura(3, f['g03'], 'Cambio de pedidos y de repartidores conectados con lluvia, frente al seco comparable.',
        'Qué señalar: la barra naranja se acorta al aumentar la intensidad. Es una descomposición del cambio, no una causa demostrada.')}
</div>

<div class="bloque"><h3>P3. Sensibilidad por zona</h3>
<div class="guion"><p>Todas las zonas empeoran con lluvia, pero no por igual. Con la misma lluvia, Santiago sube 37 puntos y Carretera
Nacional 35, frente a 11 en San Nicolás. La diferencia está en la oferta: en hora pico con lluvia los pedidos suben entre 15 % y 21 %
en todas las zonas, pero los conectados caen al 72 % en Santiago, al 79 % en Carretera Nacional y al 82 % en Santa Catarina, frente
al 96 % en San Nicolás.</p>
<p>La explicación geográfica es una hipótesis: Santiago es zona de montaña con acceso solo por carretera, Carretera Nacional es un
corredor de autopista y Santa Catarina tiene relieve. En La Fe, MTY_Apodaca_Huinalá y San Nicolás el soporte es bajo y se agrupan.</p></div></div>
{figura(4, f['g04'], 'Diferencia de horas saturadas con lluvia frente a seco comparable, por zona.',
        'El intervalo se calcula remuestreando días. Qué señalar: los dos extremos superiores y que varios intervalos tocan el cero.')}

<h3>P4. Calibración del pago a lo largo del mes</h3>
<div class="guion"><p>La referencia es la mediana del pago en horas secas de la misma zona, hora y tipo de día. De 118 horas-zona con
pago al menos 15 % sobre esa referencia y sobreoferta a la vez, 116 caen en cuatro fechas: el 22 de marzo de 15 a 17 horas, el 3 de
marzo de 8 a 10, el 7 de marzo de 15 a 16 y el 14 de marzo de 9 a 11. Son horas de poca demanda. El pago sobre la referencia en esas
horas suma unos 23.100 pesos.</p>
<p>Mientras tanto, cuatro episodios de lluvia en hora pico ocurrieron sin refuerzo. El incentivo estuvo en las horas equivocadas.</p></div>
{figura(5, f['p4'], 'Fechas con pago alto y sobreoferta, marzo de 2024.',
        'Gris: horas con pago al menos 15 % sobre la referencia. Rojo: además con sobreoferta. Qué señalar: las cuatro barras rojas.')}

<h3>P5. Pago y saturación</h3>
<div class="guion"><p>Más pago por pedido se asocia con menos saturación. En seco la relación es suave. Con lluvia, en cambio, la
saturación se mantiene cerca del 35 al 40 % hasta los 59 pesos por pedido y solo baja con claridad en el quintil más alto, al 10 %.</p>
<p>Esto es una asociación. El pago pudo fijarse en respuesta a la demanda o a la saturación previa, así que el histórico no permite
decir cuánto reduce la saturación cada peso.</p></div>
{figura(6, f['g05'], 'Porcentaje de horas-zona saturadas según el pago por pedido, en seco y con lluvia.',
        'Quintiles del pago por pedido de todas las horas. Qué señalar: la caída de la línea azul en el último quintil.')}
<div class="guion"><p>La relación no es simple. Sin controles, 10 pesos más se asocian con 2,7 puntos menos de saturación; al controlar
lluvia, zona y hora, con 11,7 puntos menos, porque el pago sube justo en las condiciones difíciles. Y depende de la lluvia y la hora:
al revisar los siete episodios de lluvia en hora pico apareció un patrón claro. Cuando el pago no se reforzó, se saturaron entre
la mitad y casi todas las horas-zona. Cuando el pago subió al menos 12,5 % sobre la referencia, la saturación casi desapareció.</p></div>
{figura(7, f['g06'], 'Episodios de lluvia en hora pico: refuerzo de pago y porcentaje de horas-zona saturadas.',
        'Cada punto agrupa las 14 zonas en tres horas pico. Qué señalar: los cuatro puntos naranjas arriba a la izquierda y los tres azules abajo a la derecha.')}
<p class="nota">Paso al bloque siguiente: "Ese patrón es la base del motor."</p>

<h2>Bloque 3. Módulo 2: motor de alertas</h2>
<p class="tiempo">5 minutos. Minuto 11 a 16.</p>
<h3>Por qué Open-Meteo</h3>
<div class="guion"><p>Elegí Open-Meteo por tres razones. No pide clave, así que el sistema corre en un entorno limpio y la
demostración no maneja otra credencial; WeatherAPI y OpenWeatherMap exigen registro y clave. Devuelve precipitación horaria en
milímetros y acepta el huso de Monterrey, igual que el libro, y el cliente rechaza una respuesta con otra unidad u otro huso. Y ofrece
pronóstico, pronóstico histórico y archivo con la misma forma, lo que permitió contrastar marzo de 2024 y medir la malla.</p>
<p>Cada zona se consulta en un punto interior de su polígono, verificado con punto en polígono. Un ciclo hace 14 consultas y el uso no
comercial es gratuito.</p></div>
<h3>Umbral y anticipación</h3>
<table>
<tr><th>Lluvia en hora pico, sin refuerzo</th><th class="num">Horas-zona</th><th class="num">Saturadas</th><th class="num">Ratio medio</th></tr>
<tr><td>Seco</td><td class="num">1.459</td><td class="num">24 %</td><td class="num">1,54</td></tr>
<tr><td>Menos de 0,5 mm</td><td class="num">42</td><td class="num">33 %</td><td class="num">1,68</td></tr>
<tr><td>De 0,5 a 2,5 mm</td><td class="num">42</td><td class="num">95 %</td><td class="num">2,72</td></tr>
<tr><td>De 2,5 a 7,6 mm</td><td class="num">60</td><td class="num">88 %</td><td class="num">2,38</td></tr>
<tr><td>Más de 7,6 mm</td><td class="num">42</td><td class="num">98 %</td><td class="num">2,83</td></tr>
</table>
<div class="guion"><p>Desde 0,5 milímetros por hora la hora pico sin refuerzo se satura casi siempre; por debajo apenas se separa del
seco. El umbral es el mismo para todas las zonas porque en el libro las 14 comparten las mismas 44 horas de lluvia; lo que cambia
por zona es el nivel, que se escala con su sensibilidad.</p>
<p>En 55 de 73 episodios la saturación empezó en la misma hora que la lluvia, así que hay que actuar antes. Con 90 minutos supuestos
para atraer repartidores, el pronóstico a una hora llega tarde; se usan dos y tres horas, con menos precisión. Esa precisión no se
ha medido; el sistema guarda cada pronóstico para contrastarlo.</p></div>
<div class="guion"><p>De ahí sale la regla R2. Si se pronostica al menos 0,5 milímetros de lluvia en hora pico y el pago vigente no está
reforzado, se alerta y se sugiere llevar el pago a 1,22 veces la referencia. Como el refuerzo se apoya en tres episodios, toda
alerta de R2 pasa por revisión humana antes de pagar.</p>
<p>En la última semana del mes, del 24 al 30 de marzo, el motor solo cubrió {pct(mot['cobertura'])} % de los eventos. Al sumarle R2,
la cobertura sube a {pct(mr2['cobertura'])} % y la precisión a {pct(mr2['precision'])} %, con {mr2['alertas'] - mot['alertas']}
alertas más en la semana. R2 sola acierta el {pct(r2['precision'])} % de las veces, pero no ve la saturación en seco: complementa
al motor, no lo reemplaza.</p></div>
{figura(8, f['g07'], 'Precisión y cobertura de cada variante en la semana del 24 al 30 de marzo.',
        f'{e["eventos"]} horas-zona saturadas en la semana, {e["eventos_en_seco"]} de ellas en seco. Qué señalar: el punto azul arriba y a la derecha del motor v1.')}
<p class="nota">Límite que conviene decir: esa semana ya se había consultado en etapas anteriores, así que la mejora es una comprobación
de consistencia y no una prueba limpia. Los siete episodios afectan a toda la ciudad a la vez.</p>

<div class="bloque">
<h3>Reproducción del 28 de marzo</h3>
<div class="guion"><p>El 28 de marzo llovió en la hora pico de la noche sin refuerzo de pago. Usando la lluvia observada como si fuera
el pronóstico, el motor v1 acierta {v1['cierre']['aciertos']} y omite {v1['cierre']['omitidos']} saturaciones. Con R2 acierta
{v2['cierre']['aciertos']} y omite {v2['cierre']['omitidos']}, con una sola falsa alarma más. La memoria convierte las
{v2['alertas']} alertas en {v2['mensajes']} mensajes, porque las repetidas no se reenvían.</p></div>
{figura(9, f['g08'], 'Reproducción del 28 de marzo con el motor v1 y con R2.',
        'Simulación con clima conocido. Qué señalar: la franja verde casi desaparece.')}
</div>
<h3>El motor corriendo en vivo</h3>
<p>En PowerShell, desde la carpeta del repositorio:</p>
<pre>$env:PYTHONPATH = "src"; .venv\\Scripts\\python -m balance_mty.vivo_v2 --xlsx "C:\\Users\\User\\Downloads\\rappi_delivery_case_data.xlsx"</pre>
<p>Imprime cada alerta en el formato del caso. Ejemplo de la ejecución del 14 de diciembre a las 10:19:</p>
<pre>Zona: Escobedo
Precipitación esperada: 0.0 mm/h a las 12:00, dentro de 2 h
Riesgo: ALTO (ratio proyectado ~2.00 según el histórico)
Acción recomendada: subir earnings de 54.10 a 67.95 MXN antes de las 10:30
Zonas secundarias a monitorear: Apodaca Centro, Cumbres Poniente, Mitras Centro, San Nicolás</pre>
<p class="nota">El resultado depende de la hora. Fuera de las horas previas a un pico puede no haber alertas, o salir marcadas sin
margen para actuar. Si eso pasa, decirlo y mostrar el ejemplo.</p>
<p class="nota">Paso al bloque siguiente: "Una alerta solo sirve si llega a tiempo y se entiende. Lo muestro en Telegram."</p>

<h2>Bloque 4. Módulo 3: agente en Telegram</h2>
<p class="tiempo">5 minutos. Minuto 16 a 21. Alrededor de 1 minuto de explicación y 4 de demostración.</p>
<div class="guion"><p>El motor fija la zona, el nivel, los montos y el plazo. Un modelo de lenguaje puede redactar el texto, pero un
validador comprueba que diga exactamente esas cifras; si algo no coincide o el modelo falla, se usa una plantilla fija. El modelo
no decide nada.</p>
<p>El mensaje tiene unas 37 palabras, con un tope de 40 para leerse en unos diez segundos. Primero va la alerta, luego el pago y la
hora límite, después las zonas a vigilar, y al final el antecedente, que sirve para comparar más adelante.</p>
<p>Si un envío falla, la cola lo reintenta hasta tres veces dentro del plazo. Si no se sabe si el primero llegó, el reintento lleva la
marca de posible reenvío y la misma referencia, para que nadie aplique el ajuste dos veces.</p></div>

<h3>Demostración en cuatro pasos</h3>
<p>En la terminal donde ya están las dos variables de entorno, desde la carpeta del repositorio:</p>
<pre>.venv\\Scripts\\python scripts\\demo_telegram.py</pre>
<p>El script crea una base nueva en <code>out/demo</code>, así que no lo afectan pruebas anteriores. En cada paso explica qué va a
pasar y espera Enter. No imprime el token ni el identificador del chat.</p>
<table>
<tr><th>Paso</th><th>Qué hace</th><th>Qué debe verse en Telegram</th><th>Qué decir</th></tr>
<tr><td>1</td><td>Alerta de R2 con 1 mm de lluvia supuesta en la próxima hora pico</td><td>Llega "Alerta alta en Apodaca Centro", con prefijo de prueba y referencia</td><td>"Lluvia ligera sin refuerzo: nivel alto, pago sugerido y hora límite."</td></tr>
<tr><td>2</td><td>La misma alerta otra vez</td><td>No llega nada</td><td>"El operador no recibe la misma alerta cada diez minutos. Las repetidas se suprimen tres horas."</td></tr>
<tr><td>3</td><td>La lluvia supuesta sube a 5 mm</td><td>Llega "Alerta crítica" para la misma zona y hora</td><td>"Si el riesgo sube, sí avisa: es una escalada y sustituye al aviso anterior."</td></tr>
<tr><td>4, opcional</td><td>Motor en vivo con el pronóstico real, sin enviar</td><td>Nada; la terminal muestra cuántas alertas emitiría ahora</td><td>"Esto es lo que diría el motor con el clima de hoy." Si no hay alertas, es normal fuera de las horas previas a un pico.</td></tr>
</table>
<p>Ejemplo del texto del paso 1, tal como salió en el ensayo:</p>
<div class="mensaje">[Ejemplo de prueba] Alerta alta en Apodaca Centro: saturación probable a las 12:00. Pago sugerido de $67,30 a $82,11 MXN,
sujeto a revisión humana antes de las 10:30. Vigilar: Escobedo, La Fe, MTY_Apodaca_Huinalá. Antecedente: 8 mar, 14 h, ratio 2,5.</div>
<p class="nota">La hora de la alerta depende de la hora de la presentación: el script elige la próxima hora pico que deje margen para
actuar. Si la presentación es de noche, la alerta será para el mediodía siguiente.</p>
<p class="nota">Si falla la red o Telegram: mostrar los mensajes de las pruebas anteriores que ya están en el chat y la página
<code>resultados/etapa4_v2/pagina_agente.html</code>, que tiene los mensajes de la reproducción. Decir qué falló, sin improvisar
una explicación.</p>

<h2>Bloque 5. Decisiones técnicas</h2>
<p class="tiempo">4 minutos. Minuto 21 a 25.</p>
<table>
<tr><th>Pieza</th><th>Elección</th><th>Por qué</th></tr>
<tr><td>Motor</td><td>Tabla de reglas versionada</td><td>Cada umbral y monto con su origen, muestra y alternativa si faltan datos</td></tr>
<tr><td>Modelo</td><td>qwen2.5:3b local con Ollama</td><td>Sin cargo por llamadas a una API y los datos no salen del equipo; como el motor fija las cifras, un modelo pequeño basta</td></tr>
<tr><td>Validador</td><td>Redacciones permitidas y plantilla de respaldo</td><td>Ninguna cifra ni zona cambia; si el modelo falla, la alerta sale igual</td></tr>
<tr><td>Memoria</td><td>SQLite por zona y episodio, ventana de 3 horas</td><td>Sobrevive a reinicios y suprime las repetidas</td></tr>
<tr><td>Entrega</td><td>Al menos una vez</td><td>Un duplicado marcado como posible reenvío cuesta menos que perder el único aviso</td></tr>
</table>
<div class="guion"><p>La decisión central es separar quién decide de quién redacta. El motor fija zona, nivel, montos y plazo; el modelo solo
pone las palabras, y un validador comprueba que repita exactamente esas cifras. La alternativa de pago al modelo local es Claude
Haiku 5.5, a unos 0,00006 dólares por alerta.</p></div>
<div class="guion"><p>Una pregunta natural es si basta con mover el presupuesto que ya existe. En cuatro días de marzo se pagó por
encima de la referencia en horas de poca demanda, con sobreoferta en 116 de 154 horas-zona. Eso suma {miles(re['presupuesto_liberado_mxn'])}
pesos. Cubrir los cuatro episodios de lluvia sin refuerzo habría costado {miles(re['costo_de_cubrir_eventos_sin_refuerzo_al_minimo_mxn'])}
al refuerzo mínimo observado y {miles(re['costo_de_cubrirlos_al_objetivo_mxn'])} al objetivo. Reasignar ayuda, pero no alcanza: la
lluvia en hora pico necesita un presupuesto propio.</p></div>
{figura(10, f['g09'], 'Gasto que se podría reasignar frente al costo de reforzar los episodios de lluvia sin refuerzo.',
        'Estimación con los pedidos recibidos; aproxima la exposición económica. Qué señalar: la barra gris no llega a la mitad de la azul.')}


<h3>Decisiones tomadas</h3>
<table>
<tr><th>Decisión</th><th>Qué se eligió</th><th>Por qué</th></tr>
<tr><td>Cómo medir la lluvia</td><td>Tres intensidades: ligera, moderada y fuerte</td><td>Permite ver si el efecto crece con la intensidad y fija el nivel de R2: ligera es alto, moderada o fuerte es crítico</td></tr>
<tr><td>Cómo usar el patrón de pago</td><td>R2 se suma al motor v1 sin reemplazarlo</td><td>El motor cubre la saturación en seco y R2 la lluvia sin refuerzo; la v1 sigue disponible para comparar</td></tr>
<tr><td>Libertad del modelo al redactar</td><td>Gramática cerrada y plantilla de respaldo</td><td>Ningún texto puede cambiar una cifra o un plazo</td></tr>
<tr><td>Garantía de entrega</td><td>Al menos una vez, con marca de posible reenvío</td><td>Un duplicado identificable cuesta menos que perder el único aviso</td></tr>
<tr><td>Orden del mensaje</td><td>Antecedente al final</td><td>El operador necesita primero qué hacer y para cuándo</td></tr>
</table>

<p class="nota">Paso al bloque siguiente: "Esto es lo que todavía no sé."</p>

<h2>Bloque 6. Limitaciones</h2>
<p class="tiempo">2 minutos. Minuto 25 a 27.</p>
<table>
<tr><th>Limitación</th><th>Con más tiempo o datos</th></tr>
<tr><td>El refuerzo de 1,22 sale de tres episodios</td><td>Probar incentivos por bloques horarios asignados al azar, con tope de gasto</td></tr>
<tr><td>La precisión del pronóstico a dos y tres horas no está medida</td><td>Contrastar los pronósticos guardados con la lluvia observada</td></tr>
<tr><td>Los 90 minutos para actuar son un supuesto</td><td>Medir la confirmación del operador y el cambio de pago</td></tr>
<tr><td>La lluvia del libro no coincide con la de Open-Meteo para esas fechas</td><td>Validar el canal en vivo antes de operar</td></tr>
<tr><td>La semana de evaluación se consultó durante el diseño</td><td>Evaluar en un mes que no haya intervenido en el diseño</td></tr>
<tr><td>R2 no se ha visto con lluvia pronosticada real</td><td>Revisarla el primer día de lluvia</td></tr>
</table>
<p class="nota">Paso al bloque siguiente: "Con esto cierro. Quedan diez minutos para preguntas."</p>

<h2>Bloque 7. Preguntas</h2>
<p class="tiempo">10 minutos. Minuto 27 a 37.</p>
<p>Las tres primeras son las preguntas de arquitectura que pide el caso.</p>
<table>
<tr><th style="width:32%">Pregunta</th><th>Respuesta</th></tr>
<tr><td>¿Cómo maneja los falsos positivos, la lluvia pronosticada que no llega?</td><td>La alerta sale de más. Todo monto de la regla de lluvia pasa por revisión humana antes de pagarse, la regla se retira si el pago ya está reforzado, y el cierre diario vincula pronóstico, alerta y saturación observada para medir cuántas alertas no se cumplieron.</td></tr>
<tr><td>¿Cuántas falsas alarmas hay?</td><td>En la semana de evaluación, el motor con R2 acertó {pct(mr2['precision'])} % de sus alertas: unas 6 de cada 10 no terminaron en saturación. Casi todas vienen del motor v1; R2 sola acierta {pct(r2['precision'])} %. Una falsa alarma cuesta un aviso; una omisión cuesta una hora saturada.</td></tr>
<tr><td>¿Cómo evita la fatiga de alertas?</td><td>Solo se envían episodios nuevos y escaladas, una alerta por zona en cada ciclo y nunca una sin margen para actuar. El 28 de marzo, {v2['alertas']} alertas se convirtieron en {v2['mensajes']} mensajes. La confirmación del operador se registra y permite medir minutos hasta el acuse y porcentaje sin confirmar.</td></tr>
<tr><td>¿Qué pasa si falla la red o el pronóstico llega incompleto?</td><td>La zona afectada baja a una alerta solo por horario, sin pago objetivo y con revisión humana. Está probado con respuestas parciales, caducadas, inválidas y sin red.</td></tr>
<tr><td>¿El modelo de lenguaje decide algo?</td><td>No. Solo redacta, y el validador rechaza cualquier texto que no repita las cifras del motor.</td></tr>
<tr><td>¿Pagar más reduce la saturación?</td><td>Los datos muestran una asociación fuerte, no un efecto medido. El pago pudo subir porque ya había demanda. Para medirlo, la propuesta es una prueba con bloques horarios asignados al azar.</td></tr>
<tr><td>¿Un refuerzo en una zona traslada el problema a la vecina?</td><td>No se observó. En 24 combinaciones comparables no hubo traslado, aunque los refuerzos del mes cubrieron varias zonas a la vez y eso limita la comparación.</td></tr>
<tr><td>¿Cómo escalaría a otras ciudades?</td><td>El código y el flujo se reutilizan. Por ciudad se cargan polígonos e historial y se recalibran umbrales, pagos de referencia y tiempo para actuar, con una evaluación propia antes de emitir alertas. Las consultas de clima crecen una por zona y ciclo; con cientos de zonas conviene agrupar las que comparten celda de la malla.</td></tr>
<tr><td>¿Cuánto cuesta operarlo?</td><td>Open-Meteo, 14 consultas por ciclo. Redactar con Claude Haiku 5.5 las {miles(haiku_t['solicitudes'])} alertas del mes costaría entre {coma(haiku_t['bajo']['usd'], 2)} y {coma(haiku_t['alto']['usd'], 2)} dólares, y solo las {haiku_n['solicitudes']} nuevas y escaladas, entre {coma(haiku_n['bajo']['usd'], 2)} y {coma(haiku_n['alto']['usd'], 2)}. Con modelo local o con la plantilla, que es lo que usa la demostración, sin cargo por llamadas a una API.</td></tr>
<tr><td>¿Los días de pago suben la demanda?</td><td>No en este mes. Ver la figura 11.</td></tr>
</table>

{figura(11, f['g10'], 'Índice de pedidos de cada día en horas secas.',
        'Pedidos de cada zona y hora seca divididos entre la media de esa zona y hora en el mes; 1 es lo habitual. En México la nómina suele pagarse por quincena, el 15 y el último día del mes; como el 31 de marzo cayó en domingo, el pago de fin de mes se toma el viernes 29, que además fue Viernes Santo. Se marcan los días de pago y el siguiente.')}
<div class="guion"><p>En los días de pago y el día siguiente la demanda estuvo en su nivel habitual: quedó
{coma(abs(fp['ventanas']['principal']['diferencia_pct']))} % por {'debajo' if fp['ventanas']['principal']['diferencia_pct'] < 0 else 'encima'} del resto de días. Si se miran solo los días de pago, sube {coma(sp['diferencia_pct'])} %,
pero el {coma(sp['proporcion_de_grupos_al_azar_con_media_mayor_o_igual'] * 100)} % de los grupos de días tomados al azar sube lo
mismo o más. Con tres ventanas probadas, eso no se distingue del azar.</p></div>

<h3>Comandos de respaldo</h3>
<table>
<tr><th>Para qué</th><th>Comando, desde la carpeta del repositorio</th></tr>
<tr><td>Ensayar la demostración sin enviar</td><td><code>.venv\\Scripts\\python scripts\\demo_telegram.py --ensayo</code></td></tr>
<tr><td>Demostración con envío real</td><td><code>.venv\\Scripts\\python scripts\\demo_telegram.py</code></td></tr>
<tr><td>Cronometrar el ensayo de la presentación</td><td><code>.venv\\Scripts\\python scripts\\ensayo_30min.py</code></td></tr>
<tr><td>Regenerar esta guía</td><td><code>.venv\\Scripts\\python scripts\\guia_presentacion.py</code></td></tr>
</table>
</body></html>"""


def navegador() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if Path(p).exists():
            return p
    return shutil.which("msedge") or shutil.which("chrome")


def main() -> int:
    FIG.mkdir(parents=True, exist_ok=True)
    d = {"r": L("resultados.json"), "e": L("reglas_v2/evaluacion_v2.json"), "g": L("gasto/gasto.json"),
         "fp": L("fechas_pago/fechas_pago.json"), "ct": L("costo_tokens/costo_tokens.json"), "p": L("patron/patron.json")}
    e4, e4v2 = L("etapa4/resultados_etapa4.json"), L("etapa4_v2/resultados_etapa4.json")

    def resumen(x: dict) -> dict:
        c = x["cierre_con_reproduccion_historica"]
        return {"cierre": {"aciertos": c["aciertos"], "falsas_alarmas": c["falsas_alarmas"], "omitidos": c["omitidos"]},
                "alertas": x["alertas_generadas"], "mensajes": x["entrega"]["enviadas_en_simulacion"]}

    d["v1"], d["v2"] = resumen(e4), resumen(e4v2)
    f = {"g01": g_mapa_calor(d["r"]), "g02": g_lluvia(d["r"]), "g03": g_mecanismo(d["r"]), "g04": g_territorial(d["r"]),
         "g05": g_pago_quintiles(d["r"]), "g06": g_patron(d["p"]), "g07": g_evaluacion(d["e"]),
         "g08": g_reproduccion(d["v1"], d["v2"]), "g09": g_gasto(d["g"]), "g10": g_fechas_pago(d["fp"])}
    shutil.copyfile(RES / "fig4_calibracion_pagos.png", FIG / "p4_calibracion.png")
    f["p4"] = "figuras/p4_calibracion.png"
    html = SAL / "guia_presentacion.html"
    html.write_text(documento(f, d), encoding="utf-8")
    nav = navegador()
    if not nav:
        print(f"No se encontró Edge ni Chrome. El HTML está en {html}; imprímelo a PDF desde el navegador.")
        return 1
    pdf = SAL / "guia_presentacion.pdf"
    if pdf.exists():
        pdf.unlink()
    with tempfile.TemporaryDirectory() as perfil:      # perfil propio: si el navegador ya está abierto, no reutiliza su proceso
        subprocess.run([nav, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={perfil}",
                        f"--print-to-pdf={pdf}", html.resolve().as_uri()], check=True, capture_output=True, timeout=120)
        for _ in range(120):                              # el lanzador puede volver antes de que el proceso hijo escriba el archivo
            if pdf.exists() and pdf.stat().st_size > 0:
                time.sleep(1)
                break
            time.sleep(0.5)
    if not pdf.exists():
        print("El navegador no generó el PDF.")
        return 1
    print(f"Guía generada: {pdf}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
