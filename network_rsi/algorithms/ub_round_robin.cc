extern "C" uint32_t rsi_select_port(const RsiFlow& f, const RsiPort*, uint32_t count)
{
    static uint32_t next[65536] = {};
    return count == 1 ? 0 : next[f.node % 65536]++ % count;
}
