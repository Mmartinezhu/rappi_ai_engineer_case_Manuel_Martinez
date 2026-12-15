import datetime as dt

from balance_mty import gasto as G
from balance_mty import motor as M
from balance_mty import pagina_v2 as PG
from balance_mty import patron as P
from balance_mty import reglas_v2 as R
from test_gasto import datos


def test_page_builds_from_computed_results_and_states_its_limits():
    recs = datos()
    train, _ = M.split(recs)
    html = PG.construir(P.analizar(recs, corte=dt.date(2024, 3, 24)), R.tabla(train, {"horaria_simple": {"tau": 0.15}}), R.evaluar(recs), G.analizar(recs, corte=dt.date(2024, 3, 24)))
    for frase in ("Justificación de reglas-v2", "asociaciones medidas", "No son pagos reales", "Qué está comprobado", "El flujo del agente con R2 no se ejecutó", "<svg", "aria-label"):
        assert frase in html
    assert "**" not in html and "<b>" not in html and "<strong>" not in html


def test_scatter_marks_boosted_and_unboosted_events_in_different_colours():
    ev = [{"fecha": "2024-03-08", "refuerzo_pago": 0.87, "pct_saturadas": 100, "con_refuerzo": False},
          {"fecha": "2024-03-12", "refuerzo_pago": 1.4, "pct_saturadas": 0, "con_refuerzo": True}]
    svg = PG._dispersion(ev)
    assert svg.count("<circle") == 2 and "#c0392b" in svg and "#1f6f8b" in svg and "08 mar" in svg


def test_missing_results_give_a_clear_message(tmp_path, capsys):
    assert PG.main(["--resultados", str(tmp_path), "--out", str(tmp_path / "p.html")]) == 2
    assert "Falta un resultado" in capsys.readouterr().out


def test_page_includes_the_neighbour_section_when_results_exist():
    from balance_mty import vecinos as V
    from test_vecinos import mundo
    datos = [r for r in mundo(12, 12)]
    res = V.analizar(datos, {"A": ["B"], "B": ["A"]}, corte=dt.date(2024, 3, 3))
    assert "eventos" in res
    from test_gasto import datos as dg
    recs = dg()
    from balance_mty import motor as M
    train, _ = M.split(recs)
    vec = V.analizar(recs, {"A": ["B"], "B": ["A"]}, corte=dt.date(2024, 3, 24))
    html = PG.construir(P.analizar(recs, corte=dt.date(2024, 3, 24)), R.tabla(train, {"horaria_simple": {"tau": 0.15}}), R.evaluar(recs), G.analizar(recs, corte=dt.date(2024, 3, 24)), None, vec)
    assert "Zonas vecinas" in html and "Traslados probables" in html and "no con un refuerzo local real" in html
