# traffic_gen — ESP32-S3 pengirim trafik 100 Hz untuk nexmon CSI (lihat README.md)
cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS $ENV{IDF_PATH}/examples/common_components/protocol_examples_common)
# Kredensial WiFi di sdkconfig.secrets (TIDAK masuk git), sisanya di sdkconfig.defaults
if(EXISTS ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.secrets)
  set(SDKCONFIG_DEFAULTS "sdkconfig.defaults;sdkconfig.secrets")
endif()
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(traffic_gen)
