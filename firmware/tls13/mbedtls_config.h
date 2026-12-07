// MicroPython v1.29.0 / Mbed TLS 3.6.6; preserve upstream RP2 hooks/algorithms.
// Reference: Mbed-TLS/mbedtls, tag mbedtls-3.6.6, include/mbedtls/mbedtls_config.h.
#include "ports/rp2/mbedtls/mbedtls_config_port.h"

#define MBEDTLS_PSA_CRYPTO_C
#define MBEDTLS_HKDF_C
#define MBEDTLS_PKCS1_V21
#define MBEDTLS_X509_RSASSA_PSS_SUPPORT
#define MBEDTLS_SSL_PROTO_TLS1_3
#define MBEDTLS_SSL_KEEP_PEER_CERTIFICATE
#define MBEDTLS_SSL_TLS1_3_COMPATIBILITY_MODE
#define MBEDTLS_SSL_TLS1_3_KEY_EXCHANGE_MODE_EPHEMERAL_ENABLED
