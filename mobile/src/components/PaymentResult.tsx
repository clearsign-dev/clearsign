import { StyleSheet, Text, View } from 'react-native';
import type { PaymentReport } from '../core/reviewPayload';
import { useColors } from '../theme';
import { ReviewResult } from './ReviewResult';

function FieldValue({ title, value }: { title: string; value: string }) {
  const colors = useColors();
  return <View style={styles.field}>
    <Text style={[styles.label, { color: colors.inkSoft }]}>{title}</Text>
    <Text style={[styles.value, { color: colors.ink }]} selectable>{value}</Text>
  </View>;
}

export function PaymentResult({ report }: { report: PaymentReport }) {
  const colors = useColors();
  const { candidate, changes, payments, chainId } = report;
  const count = changes.length;
  const unresolved = candidate.severity === 'critical' || candidate.severity === 'blind';
  const warning = unresolved ? 'Do not sign. An unresolved finding remains.'
    : count ? 'Do not sign. Check the differences with the person who approved the list.' : null;
  const panel = [styles.panel, { borderColor: colors.line, backgroundColor: colors.surface }];
  return <View style={styles.list} testID="payment-result">
    <View style={panel} accessibilityLiveRegion="polite">
      {warning && <Text accessibilityRole="header" style={[styles.stop, { color: colors.warning }]}>
        {warning}
      </Text>}
      <Text accessibilityRole="header" style={[styles.heading, { color: count ? colors.critical : colors.ink }]}>
        {count ? count + (count === 1 ? ' difference found' : ' differences found') : 'No payment differences'}
      </Text>
      <Text style={[styles.label, { color: colors.inkSoft }]}>
        Chain {chainId} · {payments.length} proposed {payments.length === 1 ? 'transfer' : 'transfers'} · Raw units
      </Text>
      {!warning && <Text style={[styles.copy, { color: colors.warning }]}>
        Check the full signing hash independently. This comparison cannot establish contract behavior.
      </Text>}
    </View>
    {changes.map(({ field, before, after }, i) => (
      <View key={i} style={[styles.panel, { backgroundColor: colors.criticalMuted, borderColor: colors.critical }]}>
        <Text style={[styles.title, { color: colors.critical }]}>{field}</Text>
        <FieldValue title="Payment list" value={before} />
        <FieldValue title="Safe proposal" value={after} />
      </View>
    ))}
    <ReviewResult result={candidate} />
    <Text accessibilityRole="header" style={[styles.heading, { color: colors.ink }]}>Proposed transfers</Text>
    {payments.map((payment, index) => (
      <View key={index} style={panel}>
        <Text style={[styles.title, { color: colors.ink }]}>Payment {index + 1}</Text>
        <FieldValue title="Recipient" value={payment.recipient} />
        <FieldValue title="Token contract" value={payment.token} />
        <FieldValue title="Amount in raw units" value={payment.amount} />
      </View>
    ))}
  </View>;
}

const styles = StyleSheet.create({
  list: { gap: 12 },
  panel: { borderRadius: 10, borderWidth: 1, padding: 15, gap: 9 },
  heading: { fontSize: 21, fontWeight: '700', letterSpacing: -0.4 },
  title: { fontSize: 16, fontWeight: '600' },
  label: { fontSize: 13, lineHeight: 19 },
  stop: { fontSize: 16, lineHeight: 22, fontWeight: '700' },
  copy: { fontSize: 15, lineHeight: 22, fontWeight: '500' },
  value: { fontSize: 14, lineHeight: 22, fontFamily: 'monospace', writingDirection: 'ltr' },
  field: { gap: 2 },
});
