// No collective stage. Split both directed ports among active flows.
struct Policy {
    void decide(const Snapshot& s, Decision& d) {
        std::vector<int> count(s.ports.size());
        for (auto& q : s.flows) if (q.unsent) {
            ++count[q.link];
            if (q.second>=0) ++count[q.second];
        }
        for (size_t i=0; i<s.flows.size(); ++i) {
            auto& q=s.flows[i];
            if (!q.unsent) continue;
            int n=count[q.link];
            if (q.second>=0) n=std::max(n,count[q.second]);
            d.grants[i].rate=s.capacity/n;
        }
        d.refresh=2e-6;
        d.combineDelayNs=200;
    }
};
