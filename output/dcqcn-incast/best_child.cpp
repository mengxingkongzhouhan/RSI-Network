// rationale: replace timer-chain state machine with an event-driven AIMD/ECN controller
// that separates probe, hold, and recovery phases, using ACK-driven alpha updates and
// one-shot timers only for pacing/backoff, avoiding long polling chains.
struct Policy {
    double alpha = 1.0;
    double target = 0.0;
    uint64_t last_cnp_ns = 0;
    unsigned phase = 0;        // 0 startup, 1 hold, 2 recover
    unsigned cnp_count = 0;
    bool pending_dec = false;
    bool saw_ack = false;

    static double clamp_rate(double r) {
        if (!(r > 0.0) || r != r) r = 100000000.0;
        if (r < 100000000.0) r = 100000000.0;
        if (r > 400000000000.0) r = 400000000000.0;
        return r;
    }

    void on_event(const Event& e, Action& a) {
        double maxr = clamp_rate((double)e.max_bps);
        double minr = clamp_rate((double)e.min_bps);
        double cur = clamp_rate(a.rate_bps > 0.0 ? a.rate_bps : (double)e.rate_bps);
        if (cur < minr) cur = minr;
        if (cur > maxr) cur = maxr;

        if (e.kind == 0) {
            target = maxr;
            phase = 0;
            alpha = 0.5;
            cnp_count = 0;
            pending_dec = false;
            saw_ack = false;
            a.rate_bps = clamp_rate(maxr * 0.5);
            a.timers[0] = 50000;
            return;
        }

        if (e.kind == 1) {
            saw_ack = true;
            if (e.cnp) {
                pending_dec = true;
                ++cnp_count;
                last_cnp_ns = e.now_ns;
                if (phase == 0) {
                    phase = 1;
                    alpha = 0.5;
                }
                // fast reaction on first burst of marks
                if (cnp_count >= 2 && phase != 2) {
                    alpha = std::min(1.0, alpha + 0.25);
                }
                a.timers[1] = 4000;
            } else {
                // gentle alpha decay on clean ACKs
                alpha = alpha * 0.9375;
                if (phase == 2 && !pending_dec) {
                    // recovery ramp handled by timer 2
                }
            }
            return;
        }

        if (e.kind == 2) {
            // alpha update tick
            alpha = alpha * 0.9375 + (pending_dec ? 0.0625 : 0.0);
            if (alpha < 0.05) alpha = 0.05;
            if (alpha > 1.0) alpha = 1.0;
            pending_dec = false;
            a.timers[0] = 50000;
            return;
        }

        if (e.kind == 3) {
            // decrease tick
            if (pending_dec) {
                double nr = cur * (1.0 - 0.5 * alpha);
                if (nr < minr) nr = minr;
                target = cur;
                a.rate_bps = clamp_rate(nr);
                pending_dec = false;
                phase = 2;
                cnp_count = 0;
                a.timers[2] = 1500000;
            } else {
                a.timers[1] = 4000;
            }
            return;
        }

        if (e.kind == 4) {
            // recovery / probe tick
            if (phase == 2) {
                if (cur < target) {
                    double step = std::max(cur * 0.05, 5000000.0);
                    double nr = cur + step;
                    if (nr > target) nr = target;
                    a.rate_bps = clamp_rate(nr);
                } else {
                    // reached prior target; probe upward cautiously
                    double step = (cur < 10000000000.0) ? 50000000.0 : 500000000.0;
                    double nr = cur + step;
                    if (nr > maxr) nr = maxr;
                    target = nr;
                    a.rate_bps = clamp_rate(nr);
                }
                a.timers[2] = 1500000;
            } else {
                // hold phase: keep rate near current, small upward probe
                double nr = cur * 1.02;
                if (nr > maxr) nr = maxr;
                a.rate_bps = clamp_rate(nr);
                a.timers[2] = 1500000;
            }
            return;
        }
    }
};