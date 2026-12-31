// A trusted native worker or a low-privilege guest worker communicates
// with the simulator over a binary pipe.
#pragma once
#include "policy-api.h"
#include "lb-api.h"
#include <cmath>
#include <stdexcept>
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
#include <csignal>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace cc {
class Client {
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
    int input = -1, output = -1;
    pid_t pid = -1;

    void exchange(void* data, size_t size, bool send) {
        auto* p = static_cast<char*>(data);
        while (size) {
            ssize_t n = send ? write(input,p,size) : read(output,p,size);
            if (n <= 0) throw std::runtime_error("policy process failed or exceeded resource limits");
            p += n;
            size -= n;
        }
    }
#endif
public:
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
    template <typename Request, typename Reply>
    void transact(Request& request, Reply& reply) {
        exchange(&request, sizeof(request), true);
        exchange(&reply, sizeof(reply), false);
    }
#endif
    Client() {
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
        int a[2], b[2];
        if (pipe(a) || pipe(b) || (pid=fork()) < 0) throw std::runtime_error("policy pipe failed");
        if (!pid) {
            if (dup2(a[0],0)<0 || dup2(b[1],1)<0) _exit(126);
            for (int fd=2; fd<256; ++fd) close(fd);
            rlimit mem{96*1024*1024,96*1024*1024}, cpu{60,60}, none{0,0};
            if (setrlimit(RLIMIT_AS,&mem) || setrlimit(RLIMIT_CPU,&cpu) ||
                setrlimit(RLIMIT_CORE,&none) || prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)) _exit(126);
#ifdef RSI_NATIVE
            if (geteuid() == 0 || setrlimit(RLIMIT_NPROC,&none)) _exit(126);
            execl("./controller","controller",static_cast<char*>(nullptr));
#else
            if (setgid(65534) || setuid(65534) || setrlimit(RLIMIT_NPROC,&none)) _exit(126);
            execl("/lib/ld-linux-x86-64.so.2","ld-linux","/controller",nullptr);
#endif
            _exit(127);
        }
        close(a[0]); close(b[1]);
        input=a[1]; output=b[0];
        signal(SIGPIPE,SIG_IGN);
#else
        throw std::runtime_error("whole policy requires RSI_NATIVE or RSI_GUEST");
#endif
    }

    ~Client() {
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
        close(input); close(output);
        kill(pid,SIGKILL);
        waitpid(pid,nullptr,0);
#endif
    }

    std::vector<int> route(lb::State& state, std::vector<lb::Demand>& flows) {
        std::vector<int> routes(flows.size(),-1);
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
        unsigned n=flows.size();
        exchange(&state,sizeof(state),true);
        exchange(&n,sizeof(n),true);
        exchange(flows.data(),n*sizeof(lb::Demand),true);
        exchange(routes.data(),n*sizeof(int),false);
#endif
        for (int path : routes)
            if (path<0 || path>=8) throw std::runtime_error("policy returned invalid L1 route");
        return routes;
    }

    Decision decide(Snapshot& s) {
        Decision d;
#if defined(RSI_GUEST) || defined(RSI_NATIVE)
        Header h{s.now,s.capacity,s.packetBits,unsigned(s.ports.size()),unsigned(s.flows.size())};
        exchange(&h,sizeof(h),true);
        exchange(s.ports.data(),s.ports.size()*sizeof(Port),true);
        exchange(s.flows.data(),s.flows.size()*sizeof(Demand),true);
        d.grants.resize(h.flows);
        exchange(&d.refresh,sizeof(d.refresh),false);
        exchange(&d.combineDelayNs,sizeof(d.combineDelayNs),false);
        exchange(d.grants.data(),d.grants.size()*sizeof(Grant),false);
#endif
        if (!(d.refresh>=2e-7 && d.refresh<=1e-4) || d.combineDelayNs<0 || d.combineDelayNs>5000)
            throw std::runtime_error("policy returned invalid refresh or admission delay");
        std::vector<double> sums(s.ports.size());
        for (size_t i=0; i<s.flows.size(); ++i) {
            const auto& f=s.flows[i];
            auto g=d.grants.at(i);
            if (!(g.firstCredit>=0 && g.firstCredit<=1 && g.rate>=0 && g.rate<=f.limit) ||
                (f.unsent ? g.rate<1 : g.rate!=0))
                throw std::runtime_error("policy returned invalid QP rate or firstCredit");
            for (int e : {f.link, f.second})
                if (e>=0 && (sums.at(e)+=g.rate)>s.capacity*(1+1e-9))
                    throw std::runtime_error("policy exceeded directed link capacity");
        }
        return d;
    }
};
} // namespace cc
