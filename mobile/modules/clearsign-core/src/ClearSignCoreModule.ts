import { NativeModule, requireOptionalNativeModule } from 'expo';

declare class ClearSignCoreModule extends NativeModule<{}> {
  apiVersion: number;
  reviewSafeJson(jsonText: string, chainId: string, version: number): Promise<string>;
  /** Pass both original JSON texts. Reject unpaired surrogates before Expo converts strings on iOS. */
  checkPayments(list: string, record: string): Promise<string>;
}

export default requireOptionalNativeModule<ClearSignCoreModule>('ClearSignCore');
