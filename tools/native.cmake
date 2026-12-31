# Included by the private ns-3-UB checkout.
# CMake resolves the release names and library directory.
file(GENERATE OUTPUT "${CMAKE_BINARY_DIR}/rsi-targets.txt"
  CONTENT "ub-quick-example=$<TARGET_FILE:scratch_ub-quick-example>
lib-core.so=$<TARGET_FILE:core>
lib-network.so=$<TARGET_FILE:network>
lib-unified-bus.so=$<TARGET_FILE:unified-bus>
")
