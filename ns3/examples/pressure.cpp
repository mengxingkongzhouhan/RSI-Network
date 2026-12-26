// Joint one/two-hop shares with persistent queue estimates and adaptive cadence.
struct Policy {
    std::vector<double> pressure;
    void decide(const Snapshot& s, Decision& d) {
        pressure.resize(s.ports.size());
        std::vector<double> sum(s.ports.size()), weight(s.flows.size());
        double peak=0;
        for (size_t e=0; e<s.ports.size(); ++e) {
            const auto& link=s.ports[e];
            pressure[e]=0.6*pressure[e]+0.4*link.queued/s.packetBits;
            peak=std::max(peak,pressure[e]);
        }
        for (size_t i=0; i<s.flows.size(); ++i) {
            auto& q=s.flows[i];
            if (!q.unsent) continue;
            double slack=std::max(0.,q.ready-s.now);
            double age=std::min(2.,(s.now-q.admitted)*1e5);
            weight[i]=(1+age)*std::sqrt(double(q.unsent))/(1+std::min(2.,slack*1e5));
            sum[q.link]+=weight[i];
            if (q.second>=0) sum[q.second]+=weight[i];
        }
        for (size_t i=0; i<s.flows.size(); ++i) {
            auto& q=s.flows[i];
            if (!q.unsent) continue;
            double grant=q.limit;
            for (int e : {q.link,q.second}) if (e>=0)
                grant=std::min(grant,s.capacity*weight[i]/sum[e]/(1+pressure[e]*0.005));
            d.grants[i]={grant,q.unsent==1 ? 0.5 : 0.0};
        }
        d.refresh=peak>2 ? 1e-6 : 3e-6;
        d.combineDelayNs=100;
    }
};
