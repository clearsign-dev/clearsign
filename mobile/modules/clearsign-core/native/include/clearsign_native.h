#ifndef CLEARSIGN_NATIVE_H
#define CLEARSIGN_NATIVE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

uint32_t clearsign_api_version(void);
size_t clearsign_max_record_bytes(void);
size_t clearsign_max_plan_bytes(void);

/* Version 0 requires a matching Safe transaction hash. Version 1 uses
 * the legacy domain and 3 uses the chain-bound Safe v1.3.0+ domain.
 * Other version values produce a v1 refusal, never an automatic review. */
intptr_t clearsign_review_safe_json(
    const uint8_t *input,
    size_t input_length,
    uint64_t chain_id,
    uint32_t version,
    uint8_t *output,
    size_t output_capacity
);

/* Supply the two original UTF-8 texts with byte counts. Limits are
 * clearsign_max_plan_bytes() and clearsign_max_record_bytes(), respectively.
 * Query with (NULL, 0), then supply a disjoint buffer of the returned size.
 * Returns the byte count of a v1 report (decimal string chainId) or refusal,
 * without a trailing NUL. Negative values indicate boundary errors. */
intptr_t clearsign_check_payments_json(
    const uint8_t *list,
    size_t list_length,
    const uint8_t *record,
    size_t record_length,
    uint8_t *output,
    size_t output_capacity
);

#ifdef __cplusplus
}
#endif

#endif
