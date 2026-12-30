#include "ns3/ub-switch.h"
#include "ns3/ub-transport.h"
#include "ns3/ub-port.h"
#include "ns3/ub-dcqcn.h"

namespace rsi
{
class DcqcnHost : public ns3::UbHostDcqcn
{
  public:
    using ns3::UbHostDcqcn::UbHostDcqcn;
};

class DcqcnSwitch : public ns3::UbSwitchDcqcn
{
  public:
    using ns3::UbSwitchDcqcn::UbSwitchDcqcn;
};

template <typename T>
ns3::UbCongestionControl*
create()
{
    ns3::Ptr<T> object = ns3::CreateObject<T>();
    T* raw = ns3::PeekPointer(object);
    raw->Ref();
    return raw;
}
} // namespace rsi

extern "C" ns3::UbCongestionControl*
rsi_create_cc(int nodeType)
{
    if (nodeType == ns3::UB_DEVICE)
    {
        return rsi::create<rsi::DcqcnHost>();
    }
    if (nodeType == ns3::UB_SWITCH)
    {
        return rsi::create<rsi::DcqcnSwitch>();
    }
    return nullptr;
}
