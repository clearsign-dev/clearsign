import { Ionicons } from '@expo/vector-icons';
import { useRef } from 'react';
import {
  ActivityIndicator, Keyboard, KeyboardAvoidingView, Platform, Pressable, ScrollView,
  StyleSheet, Text, TextInput, useWindowDimensions, View, type ScrollViewInstance,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { BrandHeader } from '../components/BrandHeader';
import { DraftNotice } from '../components/DraftNotice';
import { PaymentResult } from '../components/PaymentResult';
import { checkPayments, paymentsAvailable } from '../core/review';
import { MAX_PLAN_BYTES, MAX_RECORD_BYTES, type PaymentReport } from '../core/reviewPayload';
import { draft, useDraftForm } from '../core/useDraftForm';
import { useColors } from '../theme';

const original = require('../../assets/fixtures/payments.json');
const proposal = require('../../assets/fixtures/safe-250.json');
const exampleList = JSON.stringify(original, null, 2);
// The bundled proposal encodes addresses without the 0x prefix. Change only
// the first occurrence in a copy. The public hash belongs to the original.
const first = (original.payments[0].recipient as string).slice(2);
const copiedProposal = { ...proposal };
copiedProposal.data = proposal.data.replace(first, first.slice(0, -1) + '7');
delete copiedProposal.safeTxHash;
const pair = (list: string, record: string) => ({
  list: draft('Payment list', MAX_PLAN_BYTES, list),
  record: draft('Safe proposal', MAX_RECORD_BYTES, record),
});
const empty = pair('', '');
const changedExample = pair(exampleList, JSON.stringify(copiedProposal, null, 2));
const originalExample = pair(exampleList, JSON.stringify(proposal, null, 2));
type Side = keyof typeof empty;

export default function PaymentsScreen() {
  const colors = useColors();
  const { width, fontScale } = useWindowDimensions();
  const wide = width >= 860 && fontScale <= 1.3;
  const scroll = useRef<ScrollViewInstance>(null);
  const resultsTop = useRef(0);
  const layoutTop = useRef(0);
  const form = useDraftForm<Side, PaymentReport>(empty);
  const { fields, result, error, busy } = form;
  // Editing or replacing either input creates a new pair, even for equal text.
  const sample = fields === changedExample ? 'changed' : fields === originalExample ? 'original' : null;
  const showExample = paymentsAvailable && !fields.list.text && !fields.record.text &&
    !fields.list.issue && !fields.record.issue;
  const disabled = !paymentsAvailable || form.disabled;

  function run(example?: typeof empty) {
    // Example submissions supply both fields, so guard a pending read or review
    // here too. The form rejects taps queued against an older snapshot.
    if (!paymentsAvailable || busy) return;
    Keyboard.dismiss();
    return form.submit(
      pair => checkPayments(pair.list.text, pair.record.text),
      wide ? undefined : () => {
        scroll.current?.scrollTo({ y: layoutTop.current + resultsTop.current, animated: false });
      },
      example,
    );
  }

  function clear() {
    form.reset();
    Keyboard.dismiss();
    scroll.current?.scrollTo({ y: 0, animated: false });
  }

  function field(side: Side, label: string, prompt: string) {
    const input = fields[side];
    return <View>
      <View style={styles.row}>
        <Text style={[styles.fieldLabel, { color: colors.ink }]}>{label}</Text>
        <Pressable accessibilityRole="button" accessibilityLabel={'Import ' + label}
          disabled={busy} onPress={() => form.replace(side)} style={styles.action}>
          <Ionicons name="document-outline" size={16} color={colors.accent} />
          <Text style={[styles.link, { color: colors.accent }]}>Import</Text>
        </Pressable>
      </View>
      {input.issue && <DraftNotice field={input} active={form.attention === side}
        scroll={scroll} onKeep={() => form.keep(side)} />}
      <TextInput accessibilityLabel={side === 'list' ? 'Payment list JSON' : 'Proposed Safe JSON'}
        multiline textAlignVertical="top" autoCapitalize="none" autoCorrect={false}
        spellCheck={false} autoComplete="off" value={input.text} onChangeText={value => form.edit(side, value)}
        placeholder={prompt} placeholderTextColor={colors.inkFaint}
        style={[styles.editor, { color: colors.ink, backgroundColor: colors.surfaceMuted,
          borderColor: input.issue ? colors.critical : colors.line }]} />
    </View>;
  }
  return (
    <SafeAreaView style={[styles.page, { backgroundColor: colors.paper }]} edges={['top', 'left', 'right']}>
      <KeyboardAvoidingView style={styles.page} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={scroll} keyboardShouldPersistTaps="handled" contentContainerStyle={styles.scroll}>
          <View style={styles.wrap}>
            <BrandHeader />
            <View style={[styles.row, { marginTop: 18 }]}>
              <Text accessibilityRole="header" style={[styles.head, { color: colors.ink }]}>Compare payments</Text>
              <Pressable accessibilityRole="button" accessibilityLabel="Clear payments" onPress={clear} style={styles.action}>
                <Text style={[styles.link, { color: colors.accent }]}>Clear</Text>
              </Pressable>
            </View>
            <Text style={[styles.lead, { color: colors.inkSoft }]}>
              {showExample && 'Try the ENS example to spot a changed address. '}
              Check the proposal against an independent list. Use public test data only. Never enter keys or recovery words.
            </Text>
            <View onLayout={event => { layoutTop.current = event.nativeEvent.layout.y; }}
              style={[styles.layout, wide && styles.wide]}>
              <View style={[styles.panel, wide && styles.column, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                {!paymentsAvailable ? (
                  <Text style={[styles.copy, { color: colors.critical }]}>Payment review requires the native engine in a compatible build.</Text>
                ) : sample || showExample ? (
                  <Pressable accessibilityRole="button" testID="payment-example" disabled={busy}
                    accessibilityLabel={sample === 'changed' ? 'Original batch' : 'Load payment example'}
                    accessibilityHint={sample === 'changed' ? 'Compares the same list with the original ENS proposal.' : 'Shows a different first recipient in a test copy of the proposal.'}
                    onPress={() => run(sample === 'changed' ? originalExample : changedExample)}
                    style={[styles.action, styles.pill, { backgroundColor: colors.accentMuted, opacity: busy ? 0.5 : 1 }]}>
                    <Ionicons name="git-compare-outline" size={18} color={colors.accent} />
                    <Text style={[styles.link, { color: colors.accent }]}>
                      {sample === 'changed' ? 'Original batch' : 'Try ENS example'}
                    </Text>
                  </Pressable>
                ) : null}
                {sample && (
                  <Text style={[styles.copy, { color: colors.inkSoft }]}>
                    {sample === 'changed' ? 'The first payment would go to a different address. It ends in 6 on the list and 7 in this test copy of the proposal. We removed the original hash.' :
                      'This is the original ENS batch. The list came from the same proposal, so a match cannot tell you who should be paid.'}
                  </Text>
                )}
                {field('list', '01   Payment list', 'Paste list JSON · 32 KiB max')}
                {field('record', '02   Safe proposal', 'Paste Safe JSON · 1 MiB max')}
                <Pressable accessibilityRole="button" disabled={disabled} onPress={() => run()}
                  style={({ pressed }) => [styles.compare, { backgroundColor: colors.accent, opacity: disabled ? 0.5 : pressed ? 0.8 : 1 }]}>
                  {busy && <ActivityIndicator color={colors.onAccent} />}
                  <Text style={[styles.compareLabel, { color: colors.onAccent }]}>
                    {form.loading ? 'Reading input…' : busy ? 'Checking locally…' : 'Compare files'}
                  </Text>
                </Pressable>
                <Text style={[styles.copy, { color: colors.inkSoft }]}>
                  Safe v1.3.0+ · 1–32 supported ERC-20 transfers · Zero gas and refund fields. Amounts are raw integers.
                </Text>
              </View>
              <View style={wide && styles.result} onLayout={event => { resultsTop.current = event.nativeEvent.layout.y; }}>
                {result || error ? (
                  <View>
                    {result ? <PaymentResult report={result} /> : (
                      <View accessibilityRole="alert" style={[styles.panel, { backgroundColor: colors.criticalMuted, borderColor: colors.critical }]}>
                        <Text style={[styles.fieldLabel, { color: colors.critical }]}>Comparison stopped</Text>
                        <Text selectable style={[styles.copy, { color: colors.ink }]}>{error}</Text>
                      </View>
                    )}
                  </View>
                ) : (
                  <View style={[styles.panel, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                    <Text style={[styles.fieldLabel, { color: colors.ink }]}>No comparison yet</Text>
                    <Text style={[styles.copy, { color: colors.inkSoft }]}>
                      Check each recipient, token address and raw amount in order. A match can still carry a warning.
                    </Text>
                  </View>
                )}
              </View>
            </View>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1 },
  scroll: { padding: 16, paddingBottom: 56 },
  wrap: { alignSelf: 'center', width: '100%', maxWidth: 1180 },
  head: { fontWeight: '700', fontSize: 25, letterSpacing: -0.75, flexShrink: 1 },
  lead: { maxWidth: 630, lineHeight: 21, fontSize: 14, marginTop: 4 },
  layout: { marginTop: 18, gap: 16 },
  wide: { flexDirection: 'row', alignItems: 'flex-start' },
  column: { width: 390 },
  result: { flex: 1, minWidth: 0 },
  panel: { padding: 16, borderRadius: 12, gap: 12, borderWidth: 1 },
  fieldLabel: { fontSize: 16, fontWeight: '600', flexShrink: 1 },
  link: { fontSize: 14, fontWeight: '600', flexShrink: 1 },
  row: { flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', flexDirection: 'row', columnGap: 8 },
  action: { alignItems: 'center', flexDirection: 'row', minHeight: 44, paddingHorizontal: 5, gap: 6 },
  pill: { borderRadius: 8, paddingHorizontal: 12 },
  editor: { fontSize: 13, fontFamily: 'monospace', height: 114, lineHeight: 20, padding: 12, borderWidth: 1, borderRadius: 8 },
  copy: { fontSize: 14, lineHeight: 21 },
  compare: { marginTop: 6, minHeight: 50, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', borderRadius: 8, gap: 8 },
  compareLabel: { fontWeight: '700', fontSize: 16 },
});
