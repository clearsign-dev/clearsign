import { Ionicons } from '@expo/vector-icons';
import * as Clipboard from 'expo-clipboard';
import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  type ScrollViewInstance,
  useWindowDimensions,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { BrandHeader } from '../components/BrandHeader';
import { DraftNotice } from '../components/DraftNotice';
import { ReviewResult } from '../components/ReviewResult';
import { engineAvailable, reviewSafeJson, type ReviewResponse } from '../core/review';
import { MAX_RECORD_BYTES } from '../core/reviewPayload';
import { draft, useDraftForm } from '../core/useDraftForm';
import { useColors } from '../theme';

const bybitFixture = require('../../assets/fixtures/bybit-safe-tx.json');
const empty = { transaction: draft('Safe transaction', MAX_RECORD_BYTES) };
const example = { transaction: draft('Safe transaction', MAX_RECORD_BYTES, JSON.stringify(bybitFixture, null, 2)) };

export default function ReviewScreen() {
  const colors = useColors();
  const { width, fontScale } = useWindowDimensions();
  const wide = width >= 860 && fontScale <= 1.3;
  const stacked = width < 375 || fontScale > 1.25;
  const scroll = useRef<ScrollViewInstance>(null);
  const form = useDraftForm<'transaction', ReviewResponse>(empty);
  const { transaction } = form.fields;
  const { result, error, busy, disabled } = form;
  const [chainId, setChainId] = useState('1');
  const [version, setVersion] = useState(0);
  const resultOffset = useRef(0);
  const workspaceOffset = useRef(0);

  const clear = () => {
    form.reset();
    setVersion(0);
    setChainId('1');
    Keyboard.dismiss();
    scroll.current?.scrollTo({ y: 0, animated: false });
  };

  const review = () => {
    Keyboard.dismiss();
    return form.submit(
      fields => reviewSafeJson(fields.transaction.text, chainId.trim(), version),
      wide ? undefined : () => {
        scroll.current?.scrollTo({ y: resultOffset.current + workspaceOffset.current, animated: false });
      },
    );
  };

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: colors.paper }]} edges={['top', 'left', 'right']}>
      <KeyboardAvoidingView style={styles.safe} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={scroll} contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
          <View style={styles.maxWidth}>
            <BrandHeader />
            <View style={[styles.localStrip, { backgroundColor: colors.surface, borderColor: colors.line }]}>
              <View style={[styles.localDot, { backgroundColor: engineAvailable ? colors.clear : colors.warning }]} />
              <Text style={[styles.localText, { color: colors.inkSoft }]}>
                {engineAvailable
                  ? 'Rust engine loaded. Reviews stay on this device.'
                  : 'Native engine unavailable in this preview build.'}
              </Text>
            </View>

            <View onLayout={event => { workspaceOffset.current = event.nativeEvent.layout.y; }}
              style={[styles.workspace, wide && styles.workspaceWide]}>
              <View style={[styles.inputPanel, wide && styles.inputPanelWide, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                <View style={[styles.panelHeading, stacked && styles.stack]}>
                  <View style={styles.titleBlock}>
                    <Text style={[styles.kicker, { color: colors.inkFaint }]}>SAFE TRANSACTION</Text>
                    <Text style={[styles.heading, { color: colors.ink }]}>Review the signed fields</Text>
                  </View>
                  <Pressable
                    accessibilityLabel="Load attack example"
                    accessibilityHint="Replaces the current text with the public Bybit transaction."
                    onPress={() => form.reset(example)}
                    accessibilityRole="button"
                    style={styles.exampleButton}
                  >
                    <Ionicons name="flask-outline" size={16} color={colors.accent} />
                    <Text style={[styles.exampleText, { color: colors.accent }]}>Example</Text>
                  </Pressable>
                </View>

                <Text style={[styles.helper, { color: colors.inkSoft }]}>
                  {transaction.text
                    ? 'Check Chain ID and Safe domain. Tapping Example replaces the current text.'
                    : 'Tap Example, then Review transaction to see the Bybit warning. You can also paste or import public Safe JSON.'}
                </Text>
                <View style={[styles.toolRow, stacked && styles.stack]}>
                  <Pressable accessibilityRole="button" onPress={() => form.replace('transaction', () => Clipboard.getStringAsync())} style={[styles.toolButton, { borderColor: colors.lineStrong }]}>
                    <Ionicons name="clipboard-outline" size={17} color={colors.ink} />
                    <Text style={[styles.toolText, { color: colors.ink }]}>Paste</Text>
                  </Pressable>
                  <Pressable accessibilityRole="button" onPress={() => form.replace('transaction')} style={[styles.toolButton, { borderColor: colors.lineStrong }]}>
                    <Ionicons name="document-outline" size={17} color={colors.ink} />
                    <Text style={[styles.toolText, { color: colors.ink }]}>Import file</Text>
                  </Pressable>
                  <Pressable accessibilityRole="button" accessibilityLabel="Clear transaction" onPress={clear} style={[styles.toolButton, { borderColor: colors.lineStrong }]}>
                    <Text style={[styles.toolText, { color: colors.ink }]}>Clear</Text>
                  </Pressable>
                </View>
                {transaction.issue && (
                  <DraftNotice field={transaction} active={form.attention === 'transaction'}
                    scroll={scroll} onKeep={() => form.keep('transaction')} />
                )}
                <TextInput
                  accessibilityLabel="Safe transaction JSON"
                  autoCapitalize="none"
                  autoCorrect={false}
                  multiline
                  onChangeText={value => form.edit('transaction', value)}
                  placeholder="Paste Safe transaction JSON"
                  placeholderTextColor={colors.inkFaint}
                  spellCheck={false}
                  style={[styles.editor, { backgroundColor: colors.surfaceMuted, borderColor: transaction.issue ? colors.critical : colors.line, color: colors.ink }]}
                  textAlignVertical="top"
                  value={transaction.text}
                />

                <View style={[styles.fieldsRow, stacked && styles.stack]}>
                  <View style={!stacked && styles.chainField}>
                    <Text style={[styles.fieldLabel, { color: colors.inkSoft }]}>Chain ID</Text>
                    <TextInput
                      accessibilityLabel="Chain ID"
                      keyboardType="number-pad"
                      onChangeText={(value) => { form.invalidate(); setChainId(value); }}
                      style={[styles.smallInput, { backgroundColor: colors.surfaceMuted, borderColor: colors.line, color: colors.ink }]}
                      value={chainId}
                    />
                  </View>
                  <View style={!stacked && styles.domainField}>
                    <Text style={[styles.fieldLabel, { color: colors.inkSoft }]}>Safe domain</Text>
                    <View style={[styles.segmented, { backgroundColor: colors.surfaceMuted, borderColor: colors.line }]}>
                      {[
                        ['Auto', 0],
                        ['Legacy', 1],
                        ['v1.3+', 3],
                      ].map(([label, value]) => (
                        <Pressable
                          accessibilityRole="button"
                          accessibilityHint={value === 1 ? 'For Safe v1.1.x or v1.2.0' : undefined}
                          accessibilityState={{ selected: version === value }}
                          key={String(value)}
                          onPress={() => { form.invalidate(); setVersion(Number(value)); }}
                          style={[styles.segment, version === value && { backgroundColor: colors.surface }]}
                        >
                          <Text style={[styles.segmentText, { color: version === value ? colors.ink : colors.inkFaint }]}>{label}</Text>
                        </Pressable>
                      ))}
                    </View>
                  </View>
                </View>
                <Text style={[styles.domainHint, { color: colors.inkSoft }]}>
                  Legacy covers Safe v1.1.x and v1.2.0.
                </Text>

                {error ? (
                  <View style={[styles.error, { backgroundColor: colors.criticalMuted, borderColor: colors.critical }]}>
                    <Ionicons name="alert-circle-outline" size={18} color={colors.critical} />
                    <Text style={[styles.errorText, { color: colors.ink }]}>{error}</Text>
                  </View>
                ) : null}

                <Pressable
                  accessibilityRole="button"
                  disabled={disabled}
                  onPress={review}
                  style={({ pressed }) => [
                    styles.reviewButton,
                    { backgroundColor: colors.accent, opacity: disabled ? 0.45 : pressed ? 0.82 : 1 },
                  ]}
                >
                  {busy ? <ActivityIndicator color={colors.onAccent} /> : <Ionicons name="scan" size={19} color={colors.onAccent} />}
                  <Text style={[styles.reviewText, { color: colors.onAccent }]}>
                    {form.loading ? 'Reading input…' : busy ? 'Reviewing locally' : 'Review transaction'}
                  </Text>
                </Pressable>
                <Text style={[styles.boundary, { color: colors.inkFaint }]}>Use public test data only. Compare the full hash with a trusted display.</Text>
              </View>

              <View onLayout={event => { resultOffset.current = event.nativeEvent.layout.y; }} style={[styles.resultColumn, wide && styles.resultColumnWide]}>
                {result ? (
                  <ReviewResult result={result} />
                ) : (
                  <View style={[styles.empty, { backgroundColor: colors.surface, borderColor: colors.line }]}>
                    <Ionicons name="finger-print-outline" size={34} color={colors.accent} />
                    <Text style={[styles.emptyTitle, { color: colors.ink }]}>The exact review appears here</Text>
                    <Text style={[styles.emptyText, { color: colors.inkSoft }]}>Read the warnings even when the signing hash matches the record. A match alone cannot tell you whether to sign.</Text>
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
  safe: { flex: 1 },
  stack: { flexDirection: 'column', alignItems: 'stretch' },
  scroll: { padding: 16, paddingBottom: 36 },
  maxWidth: { alignSelf: 'center', maxWidth: 1180, width: '100%' },
  localStrip: { alignItems: 'center', borderRadius: 7, borderWidth: 1, flexDirection: 'row', gap: 8, marginTop: 12, paddingHorizontal: 11, paddingVertical: 9 },
  localDot: { borderRadius: 4, height: 7, width: 7 },
  localText: { flex: 1, fontSize: 12.5, lineHeight: 18 },
  workspace: { gap: 14, marginTop: 14 },
  workspaceWide: { alignItems: 'flex-start', flexDirection: 'row' },
  inputPanel: { borderRadius: 8, borderWidth: 1, padding: 16 },
  inputPanelWide: { flexBasis: 390, flexGrow: 0, flexShrink: 0 },
  resultColumn: { minWidth: 0 },
  resultColumnWide: { flex: 1 },
  panelHeading: { alignItems: 'center', flexDirection: 'row', justifyContent: 'space-between' },
  titleBlock: { flexShrink: 1 },
  kicker: { fontSize: 10, fontWeight: '800', letterSpacing: 0 },
  heading: { fontSize: 18, fontWeight: '700', letterSpacing: 0, marginTop: 2 },
  exampleButton: { alignItems: 'center', flexDirection: 'row', gap: 5, minHeight: 44, padding: 6 },
  exampleText: { fontSize: 12.5, fontWeight: '600' },
  helper: { fontSize: 12.5, lineHeight: 18, marginTop: 14 },
  toolRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10 },
  toolButton: { alignItems: 'center', borderRadius: 6, borderWidth: 1, flexDirection: 'row', gap: 7, justifyContent: 'center', minHeight: 44, paddingHorizontal: 13 },
  toolText: { fontSize: 13, fontWeight: '600' },
  editor: { borderRadius: 7, borderWidth: 1, fontFamily: 'monospace', fontSize: 12.5, lineHeight: 18, marginTop: 10, height: 184, padding: 12 },
  fieldsRow: { flexDirection: 'row', gap: 10, marginTop: 12 },
  chainField: { flexBasis: 105 },
  domainField: { flex: 1 },
  domainHint: { fontSize: 12, lineHeight: 17, marginTop: 6 },
  fieldLabel: { fontSize: 11.5, marginBottom: 6 },
  smallInput: { borderRadius: 6, borderWidth: 1, fontSize: 14, minHeight: 46, paddingHorizontal: 11 },
  segmented: { borderRadius: 7, borderWidth: 1, flexDirection: 'row', minHeight: 46, padding: 3 },
  segment: { alignItems: 'center', borderRadius: 5, flex: 1, justifyContent: 'center' },
  segmentText: { fontSize: 11.5, fontWeight: '700' },
  error: { alignItems: 'flex-start', borderRadius: 7, borderWidth: 1, flexDirection: 'row', gap: 8, marginTop: 12, padding: 11 },
  errorText: { flex: 1, fontSize: 12.5, lineHeight: 18 },
  reviewButton: { alignItems: 'center', borderRadius: 7, flexDirection: 'row', gap: 8, justifyContent: 'center', marginTop: 14, minHeight: 48 },
  reviewText: { fontSize: 14, fontWeight: '700' },
  boundary: { fontSize: 11.5, lineHeight: 17, marginTop: 10, textAlign: 'center' },
  empty: { alignItems: 'center', borderRadius: 8, borderWidth: 1, minHeight: 280, justifyContent: 'center', padding: 30 },
  emptyTitle: { fontSize: 18, fontWeight: '700', letterSpacing: 0, marginTop: 14, textAlign: 'center' },
  emptyText: { fontSize: 13.5, lineHeight: 20, marginTop: 7, maxWidth: 420, textAlign: 'center' },
});
