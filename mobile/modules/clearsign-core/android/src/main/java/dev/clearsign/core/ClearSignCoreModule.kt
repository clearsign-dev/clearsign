package dev.clearsign.core

import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class ClearSignCoreModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("ClearSignCore")

    Constants {
      mapOf("apiVersion" to ClearSignNativeBridge.apiVersion())
    }

    AsyncFunction("reviewSafeJson") { jsonText: String, chainId: String, version: Int ->
      require(jsonText.length <= MAX_RECORD_BYTES) { "The transaction record exceeds the review limit." }
      require(jsonText.toByteArray(Charsets.UTF_8).size <= MAX_RECORD_BYTES) {
        "The transaction record exceeds the review limit."
      }
      ClearSignNativeBridge.reviewSafeJson(jsonText, chainId, version)
    }

    AsyncFunction("checkPayments") { list: String, record: String ->
      // Cheap UTF-16 preflight. JNI strictly decodes and checks the UTF-8 byte counts.
      require(list.length <= MAX_PLAN_BYTES) { "The payment list exceeds the review limit." }
      require(record.length <= MAX_RECORD_BYTES) { "The transaction record exceeds the review limit." }
      ClearSignNativeBridge.checkPayments(list, record)
    }
  }

  private companion object {
    const val MAX_PLAN_BYTES = 32 * 1024
    const val MAX_RECORD_BYTES = 1024 * 1024
  }
}
