extern "C" uint32_t rsi_select_port(const RsiFlow&, const RsiPort* ports, uint32_t count)
{
    uint32_t best = 0;
    for (uint32_t i = 1; i < count; ++i)
        if (ports[i].queue_bytes < ports[best].queue_bytes)
            best = i;
    return best;
}
