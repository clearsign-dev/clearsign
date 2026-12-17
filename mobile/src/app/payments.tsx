import { Ionicons } from '@expo/vector-icons';
import { useRef, useState } from 'react';
import {
  ActivityIndicator, Keyboard, KeyboardAvoidingView, Platform, Pressable, ScrollView,
  StyleSheet, Text, TextInput, useWindowDimensions, View, type ScrollViewInstance,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { BrandHeader } from '../components/BrandHeader';
import { PaymentResult } from '../components/PaymentResult';
import { pickJsonFile } from '../core/importFile';
import { checkPayments, paymentsAvailable } from '../core/review';
import { checkText, MAX_PLAN_BYTES, MAX_RECORD_BYTES, type PaymentReport } from '../core/reviewPayload';
import { useColors } from '../theme';

const original = require('../../assets/fixtures/payments.json');
const proposal = require('../../assets/fixtures/safe-250.json');
const first = original.payments[0].recipient as string;
const exampleList = JSON.stringify(original, null, 2);
const exampleRecord = JSON.stringify(proposal, null, 2);
const changed = exampleList.replace(first, first.slice(0, -1) + '7');
type Side = 'list' | 'record';
const empty = { list: '', record: '' };
const limits = { list: MAX_PLAN_BYTES, record: MAX_RECORD_BYTES };

export default function PaymentsScreen() {
  const colors = useColors();
  const { width, fontScale } = useWindowDimensions();
  const wide = width >= 860 && fontScale <= 1.3;
  const scroll = useRef<ScrollViewInstance>(null);
  const generation = useRef(0);
  const resultsTop = useRef(0);
  const layoutTop = useRef(0);
  const [inputs, setInputs] = useState(empty);
  const [sample, setSample] = useState<'changed' | 'matching' | null>(null);
  const [result, setResult] = useState<PaymentReport | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');

  // A file choice, edit, sample or clear supersedes pending native replies.
  function invalidate() {
    generation.current += 1;
    setResult(null);
    setError('');
    setWorking(false);
    return generation.current;
  }
  function edit(side: Side, value: string) {
    invalidate();
    setSample(null);
    try {
      checkText(value, limits[side]);
      setInputs(previous => ({ ...previous, [side]: value }));
    } catch (problem) {
      setInputs(previous => ({ ...previous, [side]: '' }));
      setError(problem instanceof Error ? problem.message : 'Use valid UTF-8 text.');
    }
  }
  async function open(side: Side) {
    const ticket = invalidate();
    setWorking(true);
    try {
      const value = await pickJsonFile(limits[side]);
      if (generation.current === ticket && value !== null) edit(side, value);
    } catch {
      if (generation.current === ticket) {
        edit(side, '');
        setError('Could not import this file. Check the file size, encoding and permissions.');
      }
    } finally {
      if (generation.current === ticket) setWorking(false);
    }
  }
  async function run(pair: typeof empty) {
    Keyboard.dismiss();
    const ticket = invalidate();
    setWorking(true);
    try {
      const report = await checkPayments(pair.list, pair.record);
      if (generation.current === ticket) setResult(report);
    } catch (problem) {
      if (generation.current === ticket) {
        setError(problem instanceof Error ? problem.message : 'The comparison could not be completed.');
      }
    } finally {
      if (generation.current === ticket) {
        setWorking(false);
        if (!wide) requestAnimationFrame(() => {
          if (generation.current === ticket) {
            scroll.current?.scrollTo({ y: layoutTop.current + resultsTop.current, animated: false });
          }
        });
      }
    }
  }
  function demo(matching: boolean) {
    const pair = { list: matching ? exampleList : changed, record: exampleRecord };
    setInputs(pair);
    setSample(matching ? 'matching' : 'changed');
    void run(pair);
  }
  function clear() {
    invalidate();
    Keyboard.dismiss();
    setInputs(empty);
    setSample(null);
    scroll.current?.scrollTo({ y: 0, animated: false });
  }

  const disabled = !paymentsAvailable || working || !inputs.list.trim() || !inputs.record.trim();
  function field(side: Side, label: string, prompt: string) {
    return <View>
      <View style={styles.row}>
        <Text style={[styles.fieldLabel, { color: colors.ink }]}>{label}</Text>
        <Pressable accessibilityRole="button" accessibilityLabel={'Import ' + label}
          disabled={working} onPress={() => open(side)} style={styles.action}>
          <Ionicons name="document-outline" size={16} color={colors.accent} />
          <Text style={[styles.link, { color: colors.accent }]}>Import</Text>
        </Pressable>
      </View>
      <TextInput accessibilityLabel={side === 'list' ? 'Payment list JSON' : 'Proposed Safe JSON'}
        multiline textAlignVertical="top" autoCapitalize="none" autoCorrect={false}
        spellCheck={false} autoComplete="off" value={inputs[side]} onChangeText={value => edit(side, value)}
        placeholder={prompt} placeholderTextColor={colors.inkFaint}
        style={[styles.editor, { color: colors.ink, backgroundColor: colors.surfaceMuted, borderColor: colors.line }]} />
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
              Get the payment list independently of the Safe proposal. Review public test data only. Never enter keys or recovery words.
            </Text>
            <View onLayout={event => { layoutTop.current = event.nativeEvent.layout.y; }}
              style={[styles.layout, wide && styles.wide]}>
              <View style={[styles.panel, wide && styles.column, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                {!paymentsAvailable ? (
                  <Text style={[styles.copy, { color: colors.critical }]}>Payment review requires the native engine in a compatible build.</Text>
                ) : sample || (!inputs.list && !inputs.record) ? (
                  <Pressable accessibilityRole="button" testID="payment-example"
                    accessibilityLabel={sample === 'changed' ? 'Use matching list' : 'Load payment example'}
                    onPress={() => demo(sample === 'changed')}
                    style={[styles.action, styles.pill, { backgroundColor: colors.accentMuted }]}>
                    <Ionicons name="git-compare-outline" size={18} color={colors.accent} />
                    <Text style={[styles.link, { color: colors.accent }]}>
                      {sample === 'changed' ? 'Use matching list' : 'Try ENS example'}
                    </Text>
                  </Pressable>
                ) : null}
                {sample && (
                  <Text style={[styles.copy, { color: colors.inkSoft }]}>
                    {sample === 'changed' ? 'Test copy. The first recipient in the example list ends in 7 instead of 6.' :
                      'The example list was reconstructed from the same record. Only an independent list can establish intent.'}
                    {' '}The public ENS proposal is unchanged.
                  </Text>
                )}
                {field('list', '01   Payment list', 'Paste list JSON · 32 KiB max')}
                {field('record', '02   Safe proposal', 'Paste Safe JSON · 1 MiB max')}
                <Pressable accessibilityRole="button" disabled={!!disabled} onPress={() => run(inputs)}
                  style={({ pressed }) => [styles.compare, { backgroundColor: colors.accent, opacity: disabled ? 0.5 : pressed ? 0.8 : 1 }]}>
                  {working && <ActivityIndicator color={colors.onAccent} />}
                  <Text style={[styles.compareLabel, { color: colors.onAccent }]}>{working ? 'Checking locally…' : 'Compare files'}</Text>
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
                    <Text style={[styles.copy, { color: colors.inkSoft }]}>See each change alongside the proposed transfer and the full signing hash.</Text>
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
