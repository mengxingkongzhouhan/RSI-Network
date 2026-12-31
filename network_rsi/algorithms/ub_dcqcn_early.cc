#include "ns3/ub-switch.h"
#include "ns3/ub-transport.h"
#include "ns3/ub-port.h"
#include "ns3/ub-dcqcn.h"

namespace rsi
{
class EarlySwitch : public ns3::UbSwitchDcqcn
{
  public:
    void OnSwitchAttached(ns3::Ptr<ns3::UbSwitch> sw) override
    {
        ns3::UbSwitchDcqcn::OnSwitchAttached(sw);
        // Shorten the probabilistic marking region without moving Kmin.
        if (m_kmaxBytes > m_kminBytes + 1)
            m_kmaxBytes = m_kminBytes + (m_kmaxBytes - m_kminBytes) / 2;
    }
};
}

extern "C" ns3::UbCongestionControl* rsi_create_cc(int nodeType)
{
    ns3::Ptr<ns3::UbCongestionControl> policy;
    if (nodeType == ns3::UB_DEVICE)
        policy = ns3::CreateObject<ns3::UbHostDcqcn>();
    else if (nodeType == ns3::UB_SWITCH)
        policy = ns3::CreateObject<rsi::EarlySwitch>();
    else
        return nullptr;
    policy->Ref();
    return ns3::PeekPointer(policy);
}
