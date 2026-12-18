import ClearSignCore from '../../modules/clearsign-core/src/ClearSignCoreModule';
import {
  checkText, exceedsU64, isReviewResponse, MAX_PLAN_BYTES, MAX_RECORD_BYTES,
  readPaymentReport, type PaymentReport, type ReviewResponse,
} from './reviewPayload';

export type { ReviewResponse, ReviewSection, ReviewSeverity, ReviewFinding } from './reviewPayload';
export const engineAvailable = ClearSignCore?.apiVersion === 1;
export const paymentsAvailable = engineAvailable && typeof ClearSignCore?.checkPayments === 'function';

export async function checkPayments(list: string, record: string): Promise<PaymentReport> {
  checkText(list, MAX_PLAN_BYTES);
  checkText(record, MAX_RECORD_BYTES);
  if (!ClearSignCore || !paymentsAvailable) {
    throw Error('This build does not contain a compatible native payment reviewer.');
  }
  const reply = await ClearSignCore.checkPayments(list, record);
  return readPaymentReport(reply);
}

export async function reviewSafeJson(
  jsonText: string,
  chainId: string,
  version: number,
): Promise<ReviewResponse> {
  if (!/^[0-9]+$/.test(chainId) || exceedsU64(chainId)) {
    throw new Error('Chain ID must be a whole number from 0 through 18446744073709551615.');
  }
  if (version !== 0 && version !== 1 && version !== 3) {
    throw new Error('Safe domain must be Auto, Legacy (v1.1.x or v1.2.0), or v1.3.0 and later.');
  }
  if (!ClearSignCore) {
    throw new Error(
      'The native ClearSign engine is not in this build. Use a ClearSign development or release build, not Expo Go.',
    );
  }
  if (ClearSignCore.apiVersion !== 1) {
    throw new Error(`Unsupported ClearSign native API version: ${ClearSignCore.apiVersion}.`);
  }

  checkText(jsonText, MAX_RECORD_BYTES);
  const text = await ClearSignCore.reviewSafeJson(jsonText, chainId, version);
  const value: unknown = JSON.parse(text);
  if (!isReviewResponse(value)) {
    throw new Error('The native ClearSign engine returned a response this app cannot verify.');
  }
  return value;
}
