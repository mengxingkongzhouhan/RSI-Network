def weight_a(cap_a, cap_b, bg_a, bg_b, delay_a, delay_b, offered):
    ha = max(cap_a - bg_a, 0.0) + 1e-3
    hb = max(cap_b - bg_b, 0.0) + 1e-3
    ra = ha / (ha + hb)
    rb = 1.0 - ra
    da = delay_a + 1.0
    db = delay_b + 1.0
    ta = rb * da
    tb = ra * db
    w = (ra * tb) / (ra * tb + rb * ta + 1e-9)
    w = w * min(1.0, (ha + hb) / (offered + 1e-3)) + 0.5 * (1.0 - min(1.0, (ha + hb) / (offered + 1e-3)))
    return max(0.0, min(1.0, w))