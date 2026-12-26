def weight_a(cap_a, cap_b, bg_a, bg_b, delay_a, delay_b, offered):
    ha = max(cap_a - bg_a, 0.0) + 1e-3
    hb = max(cap_b - bg_b, 0.0) + 1e-3
    da = delay_a + 1.0
    db = delay_b + 1.0
    sa = ha / (ha + hb)
    sb = hb / (ha + hb)
    pa = sa * db
    pb = sb * da
    base = pa / (pa + pb + 1e-9)
    load = (ha + hb) / (offered + 1e-3)
    blend = max(0.0, min(1.0, load * 0.4))
    sharp = base * base * base
    sharp = sharp / (sharp + (1.0 - base) * (1.0 - base) * (1.0 - base) + 1e-9)
    w = blend * sharp + (1.0 - blend) * 0.5
    return max(0.0, min(1.0, w))