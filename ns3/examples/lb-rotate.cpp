struct Policy {
    int next[128]={};
    void route(const State&, const std::vector<Demand>& flows, std::vector<int>& out) {
        for (size_t i=0;i<flows.size();++i) out[i]=next[flows[i].src]++%8;
    }
};
