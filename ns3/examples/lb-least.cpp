struct Policy {
    void route(const State& s, const std::vector<Demand>& flows, std::vector<int>& out) {
        State load=s;
        for (size_t i=0;i<flows.size();++i) {
            auto f=flows[i];
            int best=0, cost=100000000;
            for (int j=0;j<8;++j) {
                int k=(f.trace+j)%8;
                int value=load.up[f.src][k]+load.down[f.dst][k];
                if (value<cost) { cost=value; best=k; }
            }
            out[i]=best;
            load.up[f.src][best]+=f.packets;
            load.down[f.dst][best]+=f.packets;
        }
    }
};
