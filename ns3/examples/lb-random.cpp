struct Policy {
    void route(const State&, const std::vector<Demand>& flows, std::vector<int>& out) {
        for (size_t i=0;i<flows.size();++i) out[i]=flows[i].trace;
    }
};
