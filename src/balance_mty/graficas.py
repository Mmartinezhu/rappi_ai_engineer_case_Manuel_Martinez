"""Cinco visualizaciones PNG (matplotlib, backend sin pantalla)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

AZUL, ROJO, GRIS, VERDE, NARANJA = "#2B6CB0", "#C53030", "#718096", "#2F855A", "#DD6B20"
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titlesize": 11, "figure.dpi": 110})
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def _pct(x, d=0):
    return f"{x * 100:.{d}f} %".replace(".", ",")


def fig1_heatmap(crit, out: Path):
    m = np.array(crit["matriz"]) * 100
    zonas = crit["zonas"]
    order = np.argsort(-m.sum(axis=1))
    fig, ax = plt.subplots(figsize=(11, 5.6))
    im = ax.imshow(m[order], aspect="auto", cmap="Reds", vmin=0)
    ax.set_xticks(range(24))
    ax.set_xticklabels(range(24))
    ax.set_yticks(range(len(zonas)))
    ax.set_yticklabels([zonas[i] for i in order])
    ax.set_xlabel("Hora local")
    ax.set_title("Proporción de horas saturadas por zona y hora (ratio mayor que 1,8), marzo de 2024")
    for i, zi in enumerate(order):
        for h in range(24):
            if m[zi, h] >= 20:
                ax.text(h, i, f"{m[zi, h]:.0f}", ha="center", va="center", fontsize=7,
                        color="white" if m[zi, h] > 45 else "black")
    cb = fig.colorbar(im, ax=ax)
    cb.set_label("% de los 30 días con saturación")
    t = crit["total"]
    fig.text(0.01, 0.01, f"{t['eventos']} horas saturadas de {t['horas_validas']:,} válidas; "
             f"{t['pedidos_expuestos']:,} pedidos expuestos (no son pérdidas comprobadas). Se rotulan celdas de 20 % o más.".replace(",", "."),
             fontsize=8, color=GRIS)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def fig2_lluvia(rain, out: Path):
    rows = rain["filas"]
    names = [f"{r['categoria']}\n({r['horas_ciudad']} h, {r['fechas']} días)" for r in rows]
    x = np.arange(len(rows))
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.6))
    w = 0.38
    a.bar(x - w / 2, [r["cambio_pedidos"] * 100 for r in rows], w, color=AZUL, label="Pedidos")
    a.bar(x + w / 2, [r["cambio_conectados"] * 100 for r in rows], w, color=NARANJA, label="Repartidores conectados")
    a.axhline(0, color="black", lw=0.8)
    a.set_xticks(x)
    a.set_xticklabels(names, fontsize=8)
    a.set_ylabel("Cambio frente a horas secas comparables (%)")
    a.set_title("Mecanismo: pedidos y conectados")
    a.legend(frameon=False, fontsize=8)
    d = np.array([r["dif_sat"] * 100 for r in rows])
    lo = np.array([r["dif_sat_ic"][0] * 100 for r in rows])
    hi = np.array([r["dif_sat_ic"][1] * 100 for r in rows])
    b.errorbar(x, d, yerr=[d - lo, hi - d], fmt="o", color=ROJO, capsize=4)
    b.axhline(0, color="black", lw=0.8)
    b.set_xticks(x)
    b.set_xticklabels(names, fontsize=8)
    b.set_ylabel("Puntos porcentuales de horas saturadas")
    b.set_title("Exceso de saturación con lluvia (IC 95 % por fecha)")
    fig.suptitle("Lluvia frente a horas secas de la misma zona, hora y día de la semana", fontsize=11)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def fig3_territorial(terr, out: Path):
    zs = sorted(terr["zonas"], key=lambda r: r["dif"])
    fig, (a, b) = plt.subplots(1, 2, figsize=(12, 5.4), gridspec_kw={"width_ratios": [1.1, 1.3]})
    y = np.arange(len(zs))
    for i, r in enumerate(zs):
        c = GRIS if r["bajo_soporte"] else AZUL
        a.errorbar(r["dif"] * 100, i, xerr=[[r["dif"] * 100 - r["ic"][0] * 100], [r["ic"][1] * 100 - r["dif"] * 100]],
                   fmt="o" if not r["bajo_soporte"] else "s", mfc=c if not r["bajo_soporte"] else "white", color=c, capsize=3)
    g = terr["global"]
    a.axvline(g["dif"] * 100, color=ROJO, ls="--", lw=1, label=f"Toda la ciudad: {g['dif'] * 100:.0f} pp".replace(".", ","))
    a.axvline(0, color="black", lw=0.8)
    a.set_yticks(y)
    a.set_yticklabels([f"{r['zona']} ({r['eventos_lluvia']} ev.)" for r in zs], fontsize=8)
    a.set_xlabel("Diferencia de riesgo con lluvia (pp), IC 95 % por fecha")
    a.set_title("Por zona (hueco: menos de 10 eventos)")
    a.legend(frameon=False, fontsize=8, loc="lower right")
    dates = sorted({d["fecha"] for d in terr["por_dia"]})
    zorder = [r["zona"] for r in zs]
    M = np.full((len(zorder), len(dates)), np.nan)
    N = np.zeros_like(M)
    for d in terr["por_dia"]:
        i, j = zorder.index(d["zona"]), dates.index(d["fecha"])
        M[i, j] = d["dif"] * 100 if d["dif"] is not None and d["horas_lluvia"] >= 3 else np.nan
        N[i, j] = d["horas_lluvia"]
    im = b.imshow(M, aspect="auto", cmap="RdBu_r", vmin=-100, vmax=100, origin="lower")
    b.set_xticks(range(len(dates)))
    b.set_xticklabels([d[8:] for d in dates], fontsize=8)
    b.set_yticks(range(len(zorder)))
    b.set_yticklabels([])
    b.set_xlabel("Día de marzo con lluvia (número en celda: horas con lluvia)")
    b.set_title("Por día y zona (pp); blanco: menos de 3 h")
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            if N[i, j]:
                b.text(j, i, int(N[i, j]), ha="center", va="center", fontsize=6.5, color="black")
    fig.colorbar(im, ax=b, label="pp")
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def fig4_calibracion(cal, out: Path):
    rows = cal["por_fecha"]
    x = np.arange(len(rows))
    fig, ax = plt.subplots(figsize=(12, 4.8))
    ax.bar(x, [r["pago_alto"] for r in rows], color="#CBD5E0", label="Horas con pago alto")
    ax.bar(x, [r["conjuntos"] for r in rows], color=ROJO, label="Pago alto y sobreoferta a la vez")
    ref = [r["ref_mismo_dia_semana"] for r in rows]
    ax.plot(x, [v if v is not None else np.nan for v in ref], "k_", ms=14, mew=2, label="Referencia: media de los demás mismos días de la semana")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{r['fecha'][8:]}\n{DIAS[r['dia']]}" for r in rows], fontsize=7)
    ax.set_ylabel("Horas por zona (14 zonas por hora)")
    ax.set_title(f"Fechas con pago alto (al menos {round((cal['factor_pago_alto'] - 1) * 100)} % sobre la referencia) y sobreoferta, marzo de 2024")
    ax.set_ylim(0, max(r["pago_alto"] for r in rows) * 1.18)
    ax.legend(frameon=False, fontsize=8, ncol=3, loc="upper center")
    for r, xi in zip(rows, x):
        if r in cal["top_fechas"][:3]:
            ax.text(xi, r["pago_alto"] + 1, f"${r['gasto_exceso']:,.0f}".replace(",", "."), ha="center", fontsize=7, color=ROJO)
    fig.text(0.01, -0.02, "Cifra roja: gasto en exceso aproximado en MXN (pago sobre la referencia multiplicado por pedidos recibidos); es una aproximación de exposición, no un gasto medido.",
             fontsize=7.5, color=GRIS)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def fig5_pago(ps, out: Path):
    q = ps["quintiles"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(11.5, 4.6), gridspec_kw={"width_ratios": [1.3, 1]})
    x = np.arange(5)
    lab = [f"Q{k + 1}" for k in range(5)]
    for key, c, name in (("todos", GRIS, "Agregado"), ("seco", AZUL, "Seco"), ("lluvia", ROJO, "Con lluvia")):
        v = [np.nan if t is None else t * 100 for t in q[key]]
        a.plot(x, v, "o-", color=c, label=name)
    for k in range(5):
        a.text(k, -4.5, f"n seco {q['n_seco'][k]}\nn lluvia {q['n_lluvia'][k]}", ha="center", fontsize=6.5, color=GRIS)
    a.set_xticks(x)
    cuts = q["cortes_mxn"]
    edges = [f"< {cuts[0]:.1f}", f"{cuts[0]:.1f} a < {cuts[1]:.1f}", f"{cuts[1]:.1f} a < {cuts[2]:.1f}",
             f"{cuts[2]:.1f} a < {cuts[3]:.1f}", f"≥ {cuts[3]:.1f}"]
    a.set_xticklabels([f"{l}\n{e}".replace(".", ",") for l, e in zip(lab, edges)], fontsize=8)
    a.set_ylim(-9, None)
    a.set_ylabel("% de horas saturadas")
    a.set_title("Saturación por quintil de pago (MXN por pedido)")
    a.legend(frameon=False, fontsize=8)
    items = [("Agregado", ps["agregado"]["coef_por_10_mxn"], ps["agregado"]["ic"]),
             ("Condicionado\n(zona, hora, lluvia)", ps["condicionado"]["coef_por_10_mxn"], ps["condicionado"]["ic"])]
    for i, (n, c, ic) in enumerate(items):
        b.errorbar(c * 100, i, xerr=[[c * 100 - ic[0] * 100], [ic[1] * 100 - c * 100]], fmt="o", color=VERDE, capsize=4)
    b.axvline(0, color="black", lw=0.8)
    b.set_yticks(range(len(items)))
    b.set_yticklabels([i[0] for i in items], fontsize=8)
    b.set_ylim(-0.6, len(items) - 0.4)
    b.set_xlabel("Puntos porcentuales de saturación por cada +10 MXN (IC 95 %)")
    b.set_title("Asociación, no causalidad")
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
