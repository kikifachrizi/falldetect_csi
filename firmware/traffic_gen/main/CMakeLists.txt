idf_component_register(SRCS "traffic_gen.c" INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_wifi esp_netif nvs_flash esp_timer lwip protocol_examples_common)
