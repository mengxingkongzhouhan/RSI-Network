// This adapter and the IACC code above are ONE fully replaceable program.
struct Policy {
    iacc::Allocator allocator;

    void decide(const Snapshot& s, Decision& d) {
        iacc::Config cfg{true,3,2,0.2,1,20e-6,40e-6};
        d.refresh = cfg.refresh;
        d.combineDelayNs = 500;
        std::vector<double> cap;
        for (auto& p : s.ports) {
            iacc::Observation obs;
            if (p.stamp >= 0)
                obs.update(p.stamp,s.capacity,p.measured,p.queued,1e-4);
            cap.push_back(obs.budget(s.now,s.capacity,cfg.eta));
        }
        std::vector<iacc::Qp> qps;
        std::map<int,double> ready;
        for (auto& f : s.flows) {
            qps.push_back({f.group,f.consumer,f.link,f.unsent,f.limit,f.outstanding,f.second});
            ready[f.consumer]=f.ready;
        }
        auto rates=allocator.allocate(s.now,cfg,cap,ready,qps,s.packetBits);
        for (size_t i=0; i<rates.size(); ++i)
            d.grants[i].rate = rates[i];
    }
};
