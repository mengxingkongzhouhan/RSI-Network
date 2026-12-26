// MellanoxDcqcn per-QP state machine, dev/qp defaults. All rates in bit/s.
struct Policy {
    double alpha = 1.0;
    bool first = true, marked = false, decrease = false;
    uint64_t target = 0;
    unsigned stage = 0;

    void on_event(const Event& e, Action& a) {
        if (e.kind == 0) {
            target = e.max_bps;
        } else if (e.kind == 1 && e.cnp) {
            marked = decrease = true;
            if (first) {
                first = false;
                alpha = 1.0;
                marked = false;
                target = e.rate_bps;
                a.timers[0] = 55000;
                a.timers[1] = 4000;
            }
        } else if (e.kind == 2) {
            alpha = alpha * (15.0 / 16.0) + (marked ? 1.0 / 16.0 : 0.0);
            marked = false;
            a.timers[0] = 55000;
        } else if (e.kind == 3) {
            a.timers[1] = 4000;
            if (decrease) {
                if (stage != 0) target = e.rate_bps;
                a.rate_bps = e.rate_bps * (1.0 - alpha * 0.5);
                decrease = false;
                stage = 0;
                a.timers[2] = 1500000;
            }
        } else if (e.kind == 4) {
            a.timers[2] = 1500000;
            if (stage >= 5)
                target = std::min(e.max_bps, target + (stage == 5 ? 5000000 : 50000000));
            a.rate_bps = e.rate_bps / 2 + target / 2;
            ++stage;
        }
    }
};
