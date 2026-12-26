// Historical round 7 two-choice policy, including estimation, sampling and reverse path.
struct Policy {
    double weight(double ha, double hb, double da, double db, double demand) {
        double sa=ha/(ha+hb), sb=hb/(ha+hb);
        double pa=sa*(db+1), pb=sb*(da+1);
        double base=pa/(pa+pb+1e-9), other=1-base;
        double sharp=base*base*base;
        sharp/=sharp+other*other*other+1e-9;
        double mix=std::clamp((ha+hb)/(demand+1e-3)*0.4,0.0,1.0);
        return std::clamp(mix*sharp+(1-mix)*0.5,0.0,1.0);
    }

    void route(const State& s, const std::vector<Demand>& flows, std::vector<int>& out) {
        int up[128][8]={}, down[128][8]={};
        for (size_t i=0;i<flows.size();++i) {
            const auto& f=flows[i];
            if (s.phase==1) { out[i]=f.forward; continue; }
            int a=f.trace, b=(a+f.offset)%8;
            int x=std::max(up[f.src][a],down[f.dst][a]);
            int y=std::max(up[f.src][b],down[f.dst][b]);
            auto headroom=[](int n){return std::max(0.,400000.-n*32776.)+1e-3;};
            auto delay=[&](int n){return s.hopNs*0.002+n*65552./400000.;};
            double w=weight(headroom(x),headroom(y),delay(x),delay(y),f.packets*32776.);
            int k=f.draw<w ? a : b;
            out[i]=k;
            up[f.src][k]+=f.packets;
            down[f.dst][k]+=f.packets;
        }
    }
};
