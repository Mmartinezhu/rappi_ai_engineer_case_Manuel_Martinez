from balance_mty import costo_tokens as C


def test_estimate_scales_tokens_and_price_with_the_characters_per_token_range():
    r = C.estimar([(800, 200), (400, 100)], "claude-haiku-5-5")
    assert r["solicitudes"] == 2
    assert r["bajo"]["tokens_entrada"] == 300 and r["bajo"]["tokens_salida"] == 75      # 1200/4 y 300/4
    assert r["alto"]["tokens_entrada"] == 400 and r["alto"]["tokens_salida"] == 100     # 1200/3 y 300/3
    assert r["bajo"]["usd"] == round(300 * 0.10 / 1e6 + 75 * 0.50 / 1e6, 4)
    assert r["alto"]["usd"] >= r["bajo"]["usd"]


def test_empty_period_costs_nothing_and_unknown_model_is_rejected():
    assert C.estimar([])["bajo"]["usd"] == 0.0
    import pytest
    with pytest.raises(KeyError):
        C.estimar([(10, 10)], "modelo-inexistente")


def test_pricier_models_cost_more_for_the_same_traffic():
    t = [(1000, 150)] * 50
    assert C.estimar(t, "claude-haiku-5-5")["alto"]["usd"] < C.estimar(t, "claude-sonnet-5-5")["alto"]["usd"] < C.estimar(t, "claude-opus-5-5")["alto"]["usd"]
