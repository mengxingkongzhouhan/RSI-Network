# Included by the private ns-3-UB checkout's scratch/CMakeLists.txt.
build_exec(
  EXECNAME network-rsi
  EXECNAME_PREFIX scratch_
  SOURCE_FILES "${CMAKE_CURRENT_LIST_DIR}/../ns3/network-rsi.cc"
  DEFINITIONS RSI_NATIVE
  LIBRARIES_TO_LINK ${libpoint-to-point} ${libnetwork} ${libstats} ${libcore}
  EXECUTABLE_DIRECTORY_PATH ${CMAKE_OUTPUT_DIRECTORY}/scratch/
)

# Let CMake resolve the release names and lib vs lib64 for this distribution.
file(GENERATE OUTPUT "${CMAKE_BINARY_DIR}/rsi-targets.txt"
  CONTENT "network-rsi=$<TARGET_FILE:scratch_network-rsi>
ub-quick-example=$<TARGET_FILE:scratch_ub-quick-example>
lib-core.so=$<TARGET_FILE:core>
lib-network.so=$<TARGET_FILE:network>
lib-unified-bus.so=$<TARGET_FILE:unified-bus>
")
