// Keep all generated code in a separate, unprivileged process inside the guest.
#pragma once
#define RSI_GUEST 1
#include "policy-client.h"
#include "rdma-api.h"
#include "ns3/rdma-congestion-ops.h"
#include "ns3/qbb-header.h"
#include <memory>

namespace ns3 {
static std::unique_ptr<cc::Client> peer;
static uint64_t nextId;

class RsiOps final : public RdmaCongestionOps {
    uint64_t id = ++nextId;
    EventId timers[3];

    void step(Ptr<RdmaQueuePair> q, int kind, bool cnp) {
        rdma::Request request{id, {
            uint64_t(Simulator::Now().GetNanoSeconds()), m_ccRate.GetBitRate(),
            q->m_max_rate.GetBitRate(), rdmaHw->m_minRate.GetBitRate(),
            q->m_baseRtt, q->snd_nxt, q->snd_una, kind, cnp}};
        rdma::Action a{};
        peer->transact(request, a);
        if (!std::isfinite(a.rate_bps) || a.rate_bps <= 0)
            throw std::runtime_error("invalid RDMA policy target rate");
        for (int i=0; i<3; ++i) {
            auto d=a.timers[i];
            if (!d) continue;
            Simulator::Cancel(timers[i]);
            if (d == -1) continue;
            if (d < 500 || d > 100000000)
                throw std::runtime_error("invalid RDMA policy timer");
            timers[i] = Simulator::Schedule(NanoSeconds(d), &RsiOps::step, this, q, i+2, false);
        }
        auto bps = uint64_t(std::clamp(a.rate_bps, double(request.event.min_bps),
                                     double(request.event.max_bps)));
        if (kind == 0) {
            q->m_rate = m_ccRate = DataRate(bps);
        } else if (bps != m_ccRate.GetBitRate()) {
            ChangeRate(DataRate(bps));
        }
    }

public:
    static TypeId GetTypeId() {
        static TypeId id = TypeId("ns3::RsiOps").SetParent<RdmaCongestionOps>().AddConstructor<RsiOps>();
        return id;
    }
    std::string GetName() const override { return "RsiOps"; }
    void LazyInit(Ptr<RdmaQueuePair> q, DataRate rate) override {
        RdmaCongestionOps::LazyInit(q, rate);
        step(q, 0, false);
    }
    void HandleAck(Ptr<RdmaQueuePair> q, Ptr<Packet>, CustomHeader& h) override {
        step(q, 1, (h.ack.flags >> qbbHeader::FLAG_CNP) & 1);
    }
    void AllComplete() override {
        for (auto& timer : timers) Simulator::Cancel(timer);
        RdmaCongestionOps::AllComplete();
    }
};

TypeId RsiDcqcnType() {
    return peer ? RsiOps::GetTypeId() : MellanoxDcqcn::GetTypeId();
}
}
