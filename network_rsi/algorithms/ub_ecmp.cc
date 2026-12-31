extern "C" uint32_t rsi_select_port(const RsiFlow& f, const RsiPort*, uint32_t count)
{
    uint32_t hash = f.src * 2654435761u + f.dst;
    hash ^= (uint32_t(f.sport) << 16) | f.dport;
    hash ^= f.node * 2246822519u + f.priority;
    hash ^= hash >> 16;
    hash *= 0x7feb352du;
    hash ^= hash >> 15;
    return hash % count;
}
