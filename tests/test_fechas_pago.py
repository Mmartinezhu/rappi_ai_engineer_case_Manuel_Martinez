from balance_mty import fechas_pago as F
from test_patron import rec


def mes_plano(extra_en=(), factor=1.5, lluvia_en=(), solo_12=False):
    out = []
    for dia in range(1, 31):
        for z in "AB":
            for h in (10, 12, 19):
                aplica = h == 12 or not solo_12
                ped = 10 * (factor if dia in extra_en and aplica else 1)
                out.append(rec(dia, h, orders=ped, conn=8, zone=z, rain=3.0 if dia in lluvia_en and aplica else 0.0))
    return out


def test_flat_demand_gives_no_payday_difference():
    r = F.comparar(mes_plano(), [1, 2, 15, 16, 29, 30])
    assert r["diferencia_pct"] == 0.0 and r["indice_en_pago"] == 1.0


def test_a_boost_on_payday_windows_shows_up_and_outranks_every_ordinary_day():
    r = F.comparar(mes_plano(extra_en=(1, 2, 15, 16, 29, 30)), [1, 2, 15, 16, 29, 30])
    assert r["diferencia_pct"] > 20 and r["dias_ordinarios_con_indice_mayor_o_igual"] == 0


def test_rainy_hours_are_left_out_so_rain_demand_is_not_mistaken_for_payday():
    datos = mes_plano(extra_en=(15,), factor=2.0, lluvia_en=(15,), solo_12=True)   # el pico de las 12 del día 15 es de lluvia, no de pago
    assert F.comparar(datos, [15])["diferencia_pct"] == 0.0


def test_windows_were_fixed_beforehand_and_the_report_states_the_limits():
    assert F.VENTANAS["principal"] == [1, 2, 15, 16, 29, 30] and 27 in F.VENTANAS["adelantada"]
    res = F.analizar(mes_plano())
    assert set(res["ventanas"]) == {"principal", "adelantada", "solo_dia_de_pago"} and any("30 días" in x for x in res["limites"])
    assert F.comparar(mes_plano(), [31])["sin_comparacion"]


def test_group_mean_is_ranked_against_random_groups_of_the_same_size():
    plano = F.comparar(mes_plano(), [1, 2, 15, 16, 29, 30])
    assert plano["proporcion_de_grupos_al_azar_con_media_mayor_o_igual"] == 1.0           # sin efecto, cualquier grupo la iguala
    con = F.comparar(mes_plano(extra_en=(1, 2, 15, 16, 29, 30)), [1, 2, 15, 16, 29, 30])
    assert con["proporcion_de_grupos_al_azar_con_media_mayor_o_igual"] < 0.01             # con efecto, casi ningún grupo al azar llega
