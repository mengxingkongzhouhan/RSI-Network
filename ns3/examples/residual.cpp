// Proportional path shares, then redistribute capacity stranded on nonbinding hops.
struct Policy {
    void decide(const Snapshot& s, Decision& d) {
        std::vector<double> left(s.ports.size(),s.capacity), sum(left.size()), weights;
        for (auto& q:s.flows) {
            double w=q.unsent*(q.ready<=s.now ? 1.0 : 0.5);
            weights.push_back(w);
            if (!q.unsent) continue;
            for (int e:{q.link,q.second}) if (e>=0) sum[e]+=w;
        }
        for (size_t i=0; i<s.flows.size(); ++i) {
            auto& q=s.flows[i];
            if (!q.unsent) continue;
            double r=q.limit;
            for (int e:{q.link,q.second}) if (e>=0)
                r=std::min(r,weights[i]/sum[e]*s.capacity);
            for (int e:{q.link,q.second}) if (e>=0) left[e]-=r;
            d.grants[i]={r,1.0};
        }
        for (size_t i=0; i<s.flows.size(); ++i) {
            auto& q=s.flows[i];
            if (!q.unsent) continue;
            auto& rate=d.grants[i].rate;
            double extra=q.limit-rate;
            for (int e:{q.link,q.second}) if (e>=0) extra=std::min(extra,left[e]);
            if (extra<=0) continue;
            rate+=extra;
            for (int e:{q.link,q.second}) if (e>=0) left[e]-=extra;
        }
        d.refresh=1.5e-6;
        d.combineDelayNs=150;
    }
};
